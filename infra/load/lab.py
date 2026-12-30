"""The load tests' lab: builds it, fills it, runs the tests and writes the report.

    python3 infra/load/lab.py short                       # 5 minutes: does the lab still work
    python3 infra/load/lab.py full --old origin/main      # old and new code in turn, three times
    python3 infra/load/lab.py soak                        # 30 minutes of steady load
    python3 infra/load/lab.py copies                      # one copy of the API and two, in turn
    python3 infra/load/lab.py profile                     # where the API's time goes
    python3 infra/load/lab.py down

Needs Docker with Compose, openssl and 4 CPUs. Everything runs on this machine: there is no setting
for another address, so it can't be pointed at the live site. docs/runbooks/load-tests.md says how
to read the results."""

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import report
import results

HERE = Path(__file__).resolve().parent
REPOSITORY = HERE.parents[1]
LAB = HERE / ".lab"
OUT = LAB / "out"
API = "http://127.0.0.1:18000"
SECOND = "http://127.0.0.1:18001"
WAY = "http://127.0.0.1:18474"
# Milliseconds on the way from the database to the API. With it /ready takes as much longer than
# /health as it does live: about 65 ms on 2026-12-30.
DELAY_MS = 8
SIZE = {"tours": 2000, "people": 10_000, "bookings": 60_000}
RATES = (10, 15, 20, 25, 30, 35, 40, 50, 70, 100)
COPIES_RATES = (20, 30, 40, 50, 60, 70, 85, 100, 120, 150)
STEP_SECONDS = 25
SPIKE = {"from": 30, "peak": 30, "after": 60}
PASSWORD = "Passw0rd!"
# k6 has about two CPUs for itself. Near them, its times are its own and not the API's.
K6_BUSY = 170.0
busiest_k6: list[float] = []  # of every test, for the report


@dataclass(frozen=True)
class Setup:
    """How the API runs. In `copies` both go through the balancer. Two copies count in the
    database and one in its memory, as each would live, so the difference includes that cost."""

    copies: tuple[str, ...] = ("api",)
    addresses: tuple[str, ...] = (API,)
    target: str = "api"
    store: str = "memory"


ALONE = Setup()
SETUPS = {
    "one": Setup(target="balancer"),
    "two": Setup(("api", "api-2"), (API, SECOND), "balancer", "postgres"),
}
setup = ALONE  # what `fresh` starts


def sh(*command: str, **options: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, check=True, text=True, **options)


def compose(*command: str, image: str = "new", **options: Any) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "API_IMAGE": f"tpm-load-api:{image}",
        "RATE_LIMIT_STORE": setup.store,
        "COMPOSE_PROFILES": "copies",
    }
    return sh("docker", "compose", "-f", str(HERE / "compose.yml"), *command, env=env, **options)


def psql(database: str, *arguments: str) -> str:
    done = compose(
        "exec", "-T", "db", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-U", "tpm", "-d", database,
        *arguments, stdout=subprocess.PIPE,
    )  # fmt: skip
    return done.stdout


# --- setting up ------------------------------------------------------------------------------


def certificates() -> None:
    """The API checks who the database and the AI are, as it does live. So the lab has an authority
    of its own, which only the lab's containers believe."""
    folder = LAB / "tls"
    if (folder / "lab.crt").exists():
        return
    folder.mkdir(parents=True, exist_ok=True)
    names = "subjectAltName=DNS:way,DNS:outside,DNS:api.cloudflare.com"
    (folder / "names").write_text(names)
    openssl = [
        "openssl",
        "req",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:prime256v1",
        "-nodes",
    ]
    quiet = {"cwd": folder, "stderr": subprocess.DEVNULL}
    sh(
        *openssl,
        "-x509",
        "-days",
        "30",
        "-subj",
        "/CN=load lab",
        "-keyout",
        "ca.key",
        "-out",
        "ca.crt",
        **quiet,
    )
    sh(*openssl, "-subj", "/CN=lab", "-keyout", "lab.key", "-out", "lab.csr", **quiet)
    sh(
        "openssl", "x509", "-req", "-days", "30", "-in", "lab.csr", "-CA", "ca.crt",
        "-CAkey", "ca.key", "-CAcreateserial", "-extfile", "names", "-out", "lab.crt", **quiet,
    )  # fmt: skip


def build(old: str | None) -> None:
    """The real images: of the files here, and of another commit to compare them with."""
    dockerfile = os.environ.get("API_DOCKERFILE", str(REPOSITORY / "backend" / "Dockerfile"))
    sh(
        "docker",
        "build",
        "-q",
        "-t",
        "tpm-load-api:new",
        "-f",
        dockerfile,
        str(REPOSITORY / "backend"),
    )
    if old is None:
        return
    folder = LAB / "old"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    files = subprocess.run(
        ["git", "-C", str(REPOSITORY), "archive", old, "backend"],
        check=True,
        stdout=subprocess.PIPE,
    )
    subprocess.run(["tar", "-x", "-C", str(folder)], input=files.stdout, check=True)
    dockerfile = os.environ.get("API_DOCKERFILE", str(folder / "backend" / "Dockerfile"))
    sh("docker", "build", "-q", "-t", "tpm-load-api:old", "-f", dockerfile, str(folder / "backend"))


def call(
    method: str, address: str, body: Any = None, headers: dict[str, str] | None = None
) -> bytes:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(address, data, headers or {}, method=method)
    with urllib.request.urlopen(request, timeout=20) as answer:
        read: bytes = answer.read()
        return read


def wait_for(what: str, ready: Any, seconds: float = 120) -> None:
    until = time.monotonic() + seconds
    while True:
        try:
            ready()
            return
        except (OSError, urllib.error.HTTPError):
            if time.monotonic() > until:
                raise SystemExit(f"{what} did not start in {seconds:.0f} seconds") from None
            time.sleep(0.3)


def set_way(delay_ms: int) -> None:
    call("DELETE", f"{WAY}/proxies/db") if b'"db"' in call("GET", f"{WAY}/proxies") else None
    call("POST", f"{WAY}/proxies", {"name": "db", "listen": "0.0.0.0:5432", "upstream": "db:5432"})
    if delay_ms:
        toxic = {"type": "latency", "stream": "downstream", "attributes": {"latency": delay_ms}}
        call("POST", f"{WAY}/proxies/db/toxics", toxic)


def start_api(image: str) -> None:
    compose(
        "up", "-d", "--no-deps", "--force-recreate", *setup.copies, image=image,
        stderr=subprocess.DEVNULL,
    )  # fmt: skip
    for address in setup.addresses:
        wait_for("The API", lambda address=address: call("GET", f"{address}/ready"))
    if setup.target != "api":
        balancer = ("up", "-d", "--no-deps", "--force-recreate", setup.target)
        compose(*balancer, stderr=subprocess.DEVNULL)


def fill(image: str) -> None:
    """One filled database, `filled`. Every run gets a fresh copy of it, so all start the same."""
    compose("down", "-v", "--remove-orphans", stderr=subprocess.DEVNULL)
    compose("up", "-d", "--wait", "db", stderr=subprocess.DEVNULL)
    compose("up", "-d", "way", "outside", stderr=subprocess.DEVNULL)
    wait_for("Toxiproxy", lambda: call("GET", f"{WAY}/version"))
    set_way(0)
    start_api(image)  # applies the migrations
    code = f"from app.core.security import hash_password; print(hash_password({PASSWORD!r}))"
    hashed = compose(
        "exec", "-T", "api", "python", "-c", code, stdout=subprocess.PIPE
    ).stdout.strip()
    sizes = [part for name, count in SIZE.items() for part in ("-v", f"{name}={count}")]
    psql("tpm", *sizes, "-v", f"password_hash={hashed}", "-f", "/lab/data.sql")
    told = compose("exec", "-T", "api", "python", "/lab/people.py", stdout=subprocess.PIPE).stdout
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "target.json").write_text(told.splitlines()[-1])
    compose("stop", "api", stderr=subprocess.DEVNULL)
    psql("tpm", "-c", "VACUUM ANALYZE")
    psql("postgres", "-c", "CREATE DATABASE filled TEMPLATE tpm")
    check_rules()


def fresh(image: str) -> None:
    compose("stop", "api", "api-2", "balancer", stderr=subprocess.DEVNULL)
    psql("postgres", "-c", "DROP DATABASE IF EXISTS tpm WITH (FORCE)")
    psql("postgres", "-c", "CREATE DATABASE tpm TEMPLATE filled")
    psql("postgres", "-c", "CHECKPOINT")
    set_way(DELAY_MS)
    start_api(image)
    for address in setup.addresses:
        for path in ("/health", "/ready") * 5:  # the first ones are slower
            call("GET", address + path)


def check_rules() -> None:
    if broken := psql("tpm", "-f", "/lab/rules.sql").strip():
        raise SystemExit(f"A rule is broken:\n{broken}")


# --- watching --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Sample:
    at: float
    api_cpu: float  # percent of one CPU. Of two copies the middle, as for the memory
    api_mb: float
    db_cpu: float
    k6_cpu: float
    connections: float  # of the API to the database, in use


_UNITS = {"KiB": 1 / 1024, "MiB": 1, "GiB": 1024, "B": 1 / 1024**2}


def _mb(text: str) -> float:
    number = text.rstrip("BKMGi")
    return float(number) * _UNITS[text[len(number) :]]


class Watch:
    """Looks at the containers every two seconds, while a test runs."""

    def __init__(self) -> None:
        self.samples: list[Sample] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self) -> "Watch":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(timeout=20)

    def _run(self) -> None:
        while not self._stop.wait(1):
            try:
                self.samples.append(self._look())
            except (subprocess.CalledProcessError, KeyError, ValueError, OSError):
                continue  # a container that is just starting or ending

    def _look(self) -> Sample:
        stats = sh(
            "docker", "stats", "--no-stream", "--format", "{{json .}}", stdout=subprocess.PIPE
        )
        cpu: dict[str, float] = {}
        memory: dict[str, float] = {}
        for line in stats.stdout.splitlines():
            found = json.loads(line)
            for name in (*setup.copies, "db", "k6"):
                if found["Name"].startswith((f"tpm-load-{name}-1", f"tpm-load-{name}-run")):
                    cpu[name] = float(found["CPUPerc"].rstrip("%"))
                    memory[name] = _mb(found["MemUsage"].split(" / ")[0])
        return Sample(
            time.time(),
            statistics.mean(cpu[name] for name in setup.copies),
            statistics.mean(memory[name] for name in setup.copies),
            cpu["db"],
            cpu["k6"],
            sum(connections(address) for address in setup.addresses),
        )


def connections(address: str) -> float:
    """Each copy is asked itself: through the balancer nobody knows which one answers."""
    told = call("GET", f"{address}/metrics", headers={"Authorization": "Bearer only-for-the-lab"})
    return next(
        float(line.split()[-1])
        for line in told.decode().splitlines()
        if line.startswith('db_connections{state="in_use"}')
    )


# --- one test --------------------------------------------------------------------------------


@dataclass
class Outcome:
    run: results.Run
    samples: list[Sample]


def run(test: str, image: str, *, ready: bool = False, **settings: object) -> Outcome:
    if not ready:
        fresh(image)
    csv = OUT / "k6.csv"
    csv.unlink(missing_ok=True)
    chosen = [
        part
        for name, value in {"TEST": test, "TARGET": setup.target, **settings}.items()
        for part in ("-e", f"{name}={value}")
    ]
    with Watch() as watch:
        try:
            compose(
                "--profile", "tests", "run", "--rm", "-T", "-e", "K6_CSV_TIME_FORMAT=unix_milli",
                "k6", "run", "--quiet", "--summary-mode=disabled", "--out", "csv=/out/k6.csv",
                *chosen, "/tests/tests.js",
                image=image, stderr=subprocess.PIPE,
            )  # fmt: skip
        except subprocess.CalledProcessError as failed:
            raise SystemExit(f"k6 failed in {test}:\n{failed.stderr[-3000:]}") from None
    containers = compose("ps", "-aq", *setup.copies, stdout=subprocess.PIPE).stdout.split()
    for state in json.loads(sh("docker", "inspect", *containers, stdout=subprocess.PIPE).stdout):
        if not state["State"]["Running"] or state["State"]["OOMKilled"]:
            raise SystemExit(f"The API ended during {test}: {state['State']}")
    read = results.read(csv)
    # Before the first request k6 gets its visitors ready, with all the CPU it can find.
    sent = [r.at for requests in read.requests.values() for r in requests]
    if not sent:
        raise SystemExit(f"Not valid: k6 sent nothing in {test}.")
    samples = [s for s in watch.samples if s.at > min(sent) + 3]
    # Without them nobody knows whether k6 kept up. One look takes three seconds.
    if len(samples) < (max(sent) - min(sent)) // 10:
        raise SystemExit(f"Not valid: only {len(samples)} looks at the containers in {test}.")
    busiest = max((s.k6_cpu for s in samples), default=0.0)
    if busiest > K6_BUSY:
        raise SystemExit(f"Not valid: k6 needed {busiest:.0f}% CPU in {test}.")
    busiest_k6.append(busiest)
    check_rules()
    return Outcome(read, samples)


def look(image: str) -> None:
    """Every question of the mix once. Whatever is wrong with the lab shows here, not in a graph."""
    outcome = run("look", image)
    wrong = [r for requests in outcome.run.requests.values() for r in requests if not r.good]
    if wrong or not outcome.run.requests:
        raise SystemExit(f"The lab doesn't work: {wrong}")

    def seconds(path: str) -> float:
        times = []
        for _ in range(15):
            started = time.perf_counter()
            call("GET", API + path)
            times.append(time.perf_counter() - started)
        return statistics.median(times)

    way = (seconds("/ready") - seconds("/health")) * 1000
    print(f"{image}: the lab works. /ready takes {way:.0f} ms longer than /health (live: about 65)")


def mixed(image: str, rate: int, seconds: int = 60) -> results.Step:
    outcome = run("mixed", image, RATE=rate, SECONDS=seconds)
    return results.measure(outcome.run.requests.get(f"r{rate}", []), rate, seconds)


@dataclass(frozen=True)
class Load:
    step: results.Step
    api_cpu: float | None  # None: nobody looked in this step
    db_cpu: float | None
    connections: float | None


def steps(image: str, rates: Sequence[int] = RATES, seconds: int = STEP_SECONDS) -> list[Load]:
    outcome = run("steps", image, RATES=",".join(map(str, rates)), SECONDS=seconds)
    found = []
    first = min(r.at for r in outcome.run.requests[f"r{rates[0]}"])
    for number, rate in enumerate(rates):
        begins = first + number * seconds
        during = [s for s in outcome.samples if begins + 3 <= s.at < begins + seconds]

        def usual(name: str, during: list[Sample] = during) -> float | None:
            return statistics.median(getattr(s, name) for s in during) if during else None

        step = results.measure(outcome.run.requests.get(f"r{rate}", []), rate, seconds)
        found.append(Load(step, usual("api_cpu"), usual("db_cpu"), usual("connections")))
    return found


@dataclass(frozen=True)
class LastPlaces:
    sold: int
    refused: int  # told that it is sold out
    unanswered: int  # still told that the server is busy, or worse
    waited_p50: float
    waited_max: float


def last_places(image: str) -> LastPlaces:
    wanted = json.loads((OUT / "target.json").read_text())["wanted"]["id"]
    outcome = run("last-places", image)
    answers = [r.status for r in outcome.run.requests.get("people", []) if r.status != 503]
    theirs = f"tour_date_id = '{wanted}' AND idempotency_key LIKE 'load-%'"
    sold = int(psql("tpm", "-c", f"SELECT count(*) FROM bookings WHERE {theirs}"))
    told = answers.count(201)
    if sold < told:
        raise SystemExit(f"{told} people were told they have a place, {sold} have one.")
    return LastPlaces(
        sold=sold,
        refused=answers.count(409),
        unanswered=200 - told - answers.count(409),
        waited_p50=results.percentile(outcome.run.waited, 50),
        waited_max=max(outcome.run.waited),
    )


def spike(image: str, rate: int) -> float | None:
    ends = SPIKE["from"] + SPIKE["peak"]
    total = ends + SPIKE["after"]
    outcome = run(
        "spike",
        image,
        RATE=rate,
        SECONDS=total,
        PEAK_FROM=SPIKE["from"],
        PEAK_SECONDS=SPIKE["peak"],
    )
    normal = outcome.run.requests["normal"]
    began = min(r.at for r in normal)
    return results.recovery(normal, began + ends, began + total)


@dataclass(frozen=True)
class Soak:
    step: results.Step
    growth: float
    memory: list[float]  # MB, one for each minute


def soak(image: str, rate: int, minutes: int) -> Soak:
    outcome = run("mixed", image, RATE=rate, SECONDS=minutes * 60)
    began = outcome.samples[0].at
    memory = [
        statistics.median(some)
        for minute in range(minutes)
        if (
            some := [
                s.api_mb for s in outcome.samples if minute <= (s.at - began) / 60 < minute + 1
            ]
        )
    ]
    step = results.measure(outcome.run.requests.get(f"r{rate}", []), rate, minutes * 60)
    return Soak(step, results.growth(memory), memory)


# --- several tests ---------------------------------------------------------------------------


def machine() -> dict[str, object]:
    about = Path("/proc/cpuinfo").read_text().splitlines()
    models = [line.split(":")[1].strip() for line in about if line.startswith("model name")]
    model = models[0] if models else "unknown"
    commit = sh(
        "git", "-C", str(REPOSITORY), "rev-parse", "--short", "HEAD", stdout=subprocess.PIPE
    )
    return {
        "cpu": model,
        "cpus": os.cpu_count(),
        "commit": commit.stdout.strip(),
        "delay_ms": DELAY_MS,
    }


def save(name: str, found: dict[str, Any]) -> bool:
    """Writes the report. Whether everything passed is in it, and the answer."""
    OUT.mkdir(parents=True, exist_ok=True)
    found = {"machine": machine(), "k6_cpu": max(busiest_k6), **found}
    (OUT / f"{name}.json").write_text(json.dumps(found, indent=1, default=asdict))
    saved = json.loads((OUT / f"{name}.json").read_text())
    text, graph = report.write(name, saved)
    (OUT / f"{name}.md").write_text(text)
    if graph:
        (OUT / f"{name}.svg").write_text(graph)
    return not report.failures(name, saved)


def full(old: str | None, runs: int, rate: int) -> bool:
    images = ["old", "new"] if old else ["new"]
    build(old)
    fill(images[0])
    for image in images:
        look(image)
    found: dict[str, Any] = {
        i: {"steps": [], "mixed": [], "last_places": [], "spike": []} for i in images
    }
    for number in range(runs):
        # In turn, and each time the other one first: a machine that slows down slows both.
        for image in images if number % 2 == 0 else reversed(images):
            print(f"Run {number + 1} of {runs}, {image}", file=sys.stderr, flush=True)
            found[image]["steps"].append(steps(image))
            found[image]["mixed"].append(mixed(image, rate))
            found[image]["last_places"].append(last_places(image))
            found[image]["spike"].append(spike(image, rate // 2))
        # After every round, so that a run that is stopped still leaves what it has.
        good = save("full", {"rate": rate, **found})
    return good


def short(rate: int) -> bool:
    build(None)
    fill("new")
    look("new")
    step, places = mixed("new", rate), last_places("new")
    return save("short", {"rate": rate, "mixed": step, "last_places": places})


def long(rate: int, minutes: int) -> bool:
    build(None)
    fill("new")
    look("new")
    return save("soak", {"rate": rate, "soak": soak("new", rate, minutes)})


def copies(runs: int, rate: int) -> bool:
    """One copy, and two that share their counts. Everything else is the same."""
    global setup
    build(None)
    fill("new")
    found: dict[str, Any] = {name: {"steps": [], "mixed": [], "last_places": []} for name in SETUPS}
    for number in range(runs):
        for name in SETUPS if number % 2 == 0 else reversed(SETUPS):
            setup = SETUPS[name]
            if number == 0:
                look("new")
            print(f"Run {number + 1} of {runs}, {name}", file=sys.stderr, flush=True)
            found[name]["steps"].append(steps("new", COPIES_RATES))
            found[name]["mixed"].append(mixed("new", rate))
            found[name]["last_places"].append(last_places("new"))
        good = save("copies", {"rate": rate, **found, "counting": counting()})
    return good


def counting() -> dict[str, Any]:
    """What it costs to count in the database for all copies together."""
    set_way(DELAY_MS)
    told = compose("exec", "-T", "api", "python", "/lab/counts.py", stdout=subprocess.PIPE).stdout
    found: dict[str, Any] = json.loads(told.splitlines()[-1])
    # Without the delay, so that the database is what is busy.
    set_way(0)
    began = _db_seconds()
    busy = compose(
        "exec", "-T", "api", "python", "/lab/counts.py", "busy", stdout=subprocess.PIPE
    ).stdout
    done = json.loads(busy.splitlines()[-1])["counts"]
    return {**found, "db_ms": (_db_seconds() - began) * 1000 / done}


def _db_seconds() -> float:
    """CPU time of the database's container so far."""
    newer, older = "/sys/fs/cgroup/cpu.stat", "/sys/fs/cgroup/cpuacct/cpuacct.usage"
    read = f"cat {newer} 2>/dev/null || cat {older}"
    told = compose("exec", "-T", "db", "sh", "-c", read, stdout=subprocess.PIPE).stdout.split()
    return int(told[1]) / 1e6 if told[0] == "usage_usec" else int(told[0]) / 1e9


def profile(image: str, rate: int) -> None:
    """Where the API's time goes at this rate, for https://www.speedscope.app and in words."""
    fresh(image)
    container = compose("ps", "-q", "api", stdout=subprocess.PIPE).stdout.strip()
    pid = sh(
        "docker", "inspect", "-f", "{{.State.Pid}}", container, stdout=subprocess.PIPE
    ).stdout.strip()
    out = OUT / f"profile-{image}.txt"

    out.unlink(missing_ok=True)
    root = [] if os.geteuid() == 0 else ["sudo"]
    spy = [
        shutil.which("py-spy") or "py-spy", "record", "--pid", pid, "--duration", "30",
        "--rate", "200", "--gil", "--format", "raw", "--output", str(out),
    ]  # fmt: skip
    recording = subprocess.Popen(["sh", "-c", 'sleep 10; exec "$@"', "-", *root, *spy])
    run("mixed", image, ready=True, RATE=rate, SECONDS=50)
    if recording.wait() != 0:
        raise SystemExit("py-spy recorded nothing.")
    print(report.profile(out.read_text()))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "what", choices=["short", "full", "soak", "copies", "profile", "prepare", "down"]
    )
    parser.add_argument("--old", help="a commit to compare with")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--rate", type=int, default=20, help="requests a second")
    parser.add_argument("--minutes", type=int, default=30)
    parser.add_argument("--image", default="new", choices=["old", "new"])
    chosen = parser.parse_args()
    if chosen.runs % 2 == 0:
        parser.error("--runs has to be odd: the report gives the one in the middle")
    if chosen.what == "down":
        compose("--profile", "tests", "down", "-v", "--remove-orphans")
        return 0
    certificates()
    if chosen.what == "prepare":
        build(chosen.old)
        fill("old" if chosen.old else "new")
        look("new")
        return 0
    if chosen.what == "profile":  # after `prepare`
        profile(chosen.image, chosen.rate)
        return 0
    if chosen.what == "short":
        good = short(chosen.rate)
    elif chosen.what == "soak":
        good = long(chosen.rate, chosen.minutes)
    elif chosen.what == "copies":
        good = copies(chosen.runs, chosen.rate)
    else:
        good = full(chosen.old, chosen.runs, chosen.rate)
    print((OUT / f"{chosen.what}.md").read_text())
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
