"""The failure tests' lab: starts it, breaks one thing at a time, and checks what is left.

Everything runs on this machine in Docker. There is no setting for another address, so it can't be
pointed at the live site. docs/runbooks/failure-tests.md explains the tests."""

import contextlib
import datetime as dt
import ipaddress
import itertools
import json
import os
import random
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

HERE = Path(__file__).resolve().parent
REPOSITORY = HERE.parents[1]
TLS = HERE / ".lab" / "tls"
NAMES = (
    "db.lab", "storage.lab", "accept.paymob.com", "script.google.com", "api.mailjet.com",
    "api.cloudflare.com", "open.er-api.com",
)  # fmt: skip
WAYS = {
    "db": "db:5432",
    **dict.fromkeys(("paymob", "email", "ai", "storage"), "outside:443"),
}
SIZE = {"tours": 40, "people": 2000, "bookings": 400}
REQUEST_LIMIT = 15.0  # seconds: REQUEST_BUDGET_SECONDS, as live
# What one busy machine may add to a limit before it counts as broken. Less than the 2 seconds that
# the driver once added; backend/tests/integration/test_database_down.py measures more exactly.
SLACK = 1.5
BACK_TO_NORMAL = 30.0
COPIES = ("api", "api-2")[: int(os.environ.get("LAB_COPIES", "1"))]
FILES = ("compose.yml", "two.yml")[: len(COPIES)]


def compose(*command: str, **options: Any) -> subprocess.CompletedProcess[str]:
    project = os.environ.get("LAB_PROJECT", "tpm-failures")
    files = [part for name in FILES for part in ("-f", str(HERE / name))]
    done = subprocess.run(
        ["docker", "compose", "-p", project, *files, *command],
        check=False, text=True, capture_output=True, **options,
    )  # fmt: skip
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(command)}\n{done.stdout[-2000:]}\n{done.stderr[-4000:]}")
    return done


def certificates() -> None:
    """The API checks who it talks to, as it does live. So the lab has an authority of its own,
    which only the lab's containers believe."""
    if (TLS / "lab.crt").exists():
        return
    TLS.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.UTC)

    def certificate(name: str, key: Any, issuer: str, signer: Any, *more: Any) -> bytes:
        made = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=30))
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
                critical=False,
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()),
                critical=False,
            )
        )
        for extension, critical in more:
            made = made.add_extension(extension, critical=critical)
        return made.sign(signer, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)

    authority, server = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    signs = x509.KeyUsage(True, False, False, False, False, True, True, False, False)
    ca = certificate(
        "failure lab", authority, "failure lab", authority,
        (x509.BasicConstraints(ca=True, path_length=0), True), (signs, True),
    )  # fmt: skip
    names = x509.SubjectAlternativeName([x509.DNSName(name) for name in NAMES])
    (TLS / "ca.crt").write_bytes(ca)
    (TLS / "lab.key").write_bytes(
        server.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    (TLS / "lab.crt").write_bytes(
        certificate("lab", server, "failure lab", authority, (names, False))
    )


def wait_until(what: str, ready: Callable[[], object], seconds: float = 60) -> float:
    """How long it took."""
    started = time.monotonic()
    while True:
        with contextlib.suppress(httpx.HTTPError, OSError):
            if ready():
                return time.monotonic() - started
        if time.monotonic() - started > seconds:
            raise AssertionError(f"{what}: not in {seconds:.0f} seconds")
        time.sleep(0.2)


def unanswered(request: "Future[httpx.Response]") -> bool:
    """Whether the API died with it. The balancer in front of two copies says so with a 502."""
    try:
        return request.result().status_code == 502
    except httpx.HTTPError:
        return True


class Way:
    """The way from the API to one thing it depends on."""

    def __init__(self, name: str, address: str) -> None:
        self.name = name
        port = WAYS[name].rsplit(":", 1)[1]
        self._proxy = f"{address}/proxies/{name}"
        self._http = httpx.Client(timeout=10)
        wait_until(
            f"the way to {name}",
            lambda: self._http.get(f"{address}/version").is_success,
        )
        made = {
            "name": name,
            "listen": f"0.0.0.0:{port}",
            "upstream": WAYS[name],
            "enabled": True,
        }
        self._http.post(f"{address}/populate", json=[made]).raise_for_status()

    def _add(self, kind: str, **attributes: int) -> None:
        for stream in ("upstream", "downstream"):
            toxic = {"name": f"{kind}-{stream}", "type": kind, "stream": stream}
            self._http.post(
                f"{self._proxy}/toxics", json=toxic | {"attributes": attributes}
            ).raise_for_status()

    def slow(self, milliseconds: int) -> None:
        """Each direction takes half of it."""
        self._add("latency", latency=milliseconds // 2)

    def freeze(self) -> None:
        """Connections stay open, and nothing comes through any more."""
        self._add("timeout", timeout=0)

    def cut(self) -> None:
        """Every connection ends, and new ones are refused."""
        self._http.post(self._proxy, json={"enabled": False}).raise_for_status()

    def mend(self) -> None:
        for toxic in self._http.get(f"{self._proxy}/toxics").raise_for_status().json():
            self._http.delete(f"{self._proxy}/toxics/{toxic['name']}").raise_for_status()
        self._http.post(self._proxy, json={"enabled": True}).raise_for_status()


@dataclass
class Trip:
    """One traveler, who wants to book one date."""

    token: str
    date: dict[str, str]
    key: str = field(default_factory=lambda: f"load-{uuid.uuid4()}")

    @property
    def body(self) -> dict[str, object]:
        return {
            "tour_id": self.date["tour"], "tour_date_id": self.date["id"],
            "number_of_travelers": 2, "contact_name": "Mona Visitor",
            "contact_email": "mona@example.com", "contact_phone": "+201000000000",
        }  # fmt: skip


class Lab:
    def __init__(self) -> None:
        self.told: dict[str, str] = {}  # key: the booking its visitor was told about
        self.maybe_twice = False  # each copy may have sent one email twice in this test
        self._sent_twice: dict[str, int] = {}  # by address, in the tests before
        self._people = ""

    # --- starting ----------------------------------------------------------------------

    def start(self) -> None:
        certificates()
        if "API_IMAGE" not in os.environ:
            folder = str(REPOSITORY / "backend")
            subprocess.run(["docker", "build", "-q", "-t", "tpm-failures-api", folder], check=True)
        self.stop()
        others = ["db", "outside", *(f"way-{name}" for name in WAYS)]
        compose("up", "-d", "--wait", *others)
        self.ways = {name: Way(name, self._address(f"way-{name}", 8474)) for name in WAYS}
        self.outside = httpx.Client(base_url=self._address("outside", 8080), timeout=10)
        self.storage = self._address("way-storage", 443, "https")
        self.start_api()  # applies the migrations
        hashed = "not-a-password"  # nobody signs in: the tokens are made in fill.py
        sizes = [part for name, count in SIZE.items() for part in ("-v", f"{name}={count}")]
        self._psql(*sizes, "-v", f"password_hash={hashed}", "-f", "/lab/data.sql")
        told = compose("exec", "-T", "api", "python", "/lab/fill.py").stdout
        found = json.loads(told.splitlines()[-1])
        self.travelers = iter(found["travelers"])
        self.dates = itertools.cycle(found["dates"])
        assert self.tick()["jobs"]["exchange_rate"] == 1, "no exchange rate, so nobody can pay"
        # Reminders for the sample bookings: the first test must not break them half way.
        wait_until("all work is done", self.settled)

    def stop(self) -> None:
        compose("down", "-v", "--remove-orphans", "-t", "1")

    def _address(self, service: str, port: int, scheme: str = "http") -> str:
        return f"{scheme}://" + compose("port", service, str(port)).stdout.strip()

    def begin_api(self) -> None:
        """Starts it, if it isn't running, and doesn't wait."""
        compose("up", "-d", "--no-deps", *COPIES)

    def start_api(self) -> float:
        """Starts it, if it isn't running. How long until it was ready."""
        started = time.monotonic()
        self.begin_api()
        self.copies = {name: self._client(name) for name in COPIES}
        for name, copy in self.copies.items():
            wait_until(name, lambda copy=copy: copy.get("/ready").is_success, 90)
        if len(COPIES) == 1:
            self.http = self.copies["api"]
        else:
            compose("up", "-d", "--no-deps", "balancer")
            self.http = self._client("balancer")
            # Just after a start nginx may know only one, and then a test of two proves nothing.
            seen = set[str]()

            def both() -> bool:
                answer = self.http.get("/ready")
                if answer.is_success:
                    seen.add(answer.headers["X-Copy"].split(", ")[-1])  # the one that answered
                return len(seen) == len(COPIES)

            wait_until("the balancer uses both", both)
        return time.monotonic() - started

    def _client(self, service: str) -> httpx.Client:
        return httpx.Client(
            base_url=self._address(service, 8000),
            timeout=60,
            # Shorter than the API's 5 seconds, or a request meets a connection that just closed.
            limits=httpx.Limits(max_connections=100, keepalive_expiry=3),
            headers={"X-Proxy-Secret": "the-edge-of-the-lab-the-edge-of-the-lab"},
        )

    def kill(self, *copies: str) -> None:
        """As when the host stops it, or it runs out of memory: no warning, no goodbye. All copies,
        unless some are named."""
        compose("kill", "-s", "KILL", *(copies or COPIES))

    def stop_politely(self) -> float:
        """As when a new version replaces it: SIGTERM, and 30 seconds until SIGKILL. How long until
        it was gone."""
        started = time.monotonic()
        compose("stop", "-t", "30", *COPIES)
        return time.monotonic() - started

    # --- the database -------------------------------------------------------------------

    def _psql(self, *arguments: str) -> str:
        return compose(
            "exec",
            "-T",
            "db",
            "psql",
            "-XqAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "tpm",
            *arguments,
        ).stdout.strip()

    def sql(self, query: str) -> str:
        return self._psql("-c", query)

    @contextlib.contextmanager
    def held(self, table: str, *, saving: bool = True, seconds: float = 5) -> Iterator[None]:
        """Whoever adds a row to this table waits: in the middle of its commit, or before it."""
        when = "DEFERRABLE INITIALLY DEFERRED" if saving else "NOT DEFERRABLE"
        self.sql(f"""
            CREATE FUNCTION lab_hold() RETURNS trigger LANGUAGE plpgsql AS
              $$ BEGIN PERFORM pg_sleep({seconds}); RETURN NULL; END $$;
            CREATE CONSTRAINT TRIGGER lab_hold AFTER INSERT ON {table} {when}
              FOR EACH ROW EXECUTE FUNCTION lab_hold()""")
        try:
            yield
        finally:
            self.sql("DROP FUNCTION lab_hold CASCADE")

    def wait_for_hold(self) -> None:
        """Until somebody is held."""
        waiting = "SELECT count(*) FROM pg_stat_activity WHERE wait_event = 'PgSleep'"
        wait_until("somebody waits in the database", lambda: self.sql(waiting) != "0")

    def wait_for_no_hold(self) -> None:
        waiting = "SELECT count(*) FROM pg_stat_activity WHERE wait_event = 'PgSleep'"
        wait_until("nobody waits in the database", lambda: self.sql(waiting) == "0")

    def later(self, hours: float) -> None:
        """What is due within these hours is due now."""
        by = f"interval '{hours} hours'"
        self.sql(f"""
            UPDATE event_outbox SET available_at = available_at - {by} WHERE status = 'pending';
            UPDATE notification_deliveries
              SET next_attempt_at = next_attempt_at - {by}, lease_until = lease_until - {by}
              WHERE status IN ('pending', 'failed', 'sending');
            UPDATE payment_refunds SET next_try_at = next_try_at - {by}
              WHERE status IN ('due', 'sending')""")

    # --- what visitors do ---------------------------------------------------------------

    def ask(
        self, method: str, path: str, token: str | None = None, copy: str | None = None, **more: Any
    ) -> httpx.Response:
        """`copy`: past the balancer, to this one."""
        headers = more.pop("headers", {})
        # Everybody has their own address, as behind the real edge.
        address = str(ipaddress.IPv4Address(0x0A000001 + random.getrandbits(23)))
        headers.setdefault("X-Visitor-IP", address)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        http: httpx.Client = self.copies[copy] if copy else self.http
        return http.request(method, f"/api/v1{path}", headers=headers, **more)

    def trip(self) -> Trip:
        return Trip(next(self.travelers), next(self.dates))

    def book(self, trip: Trip, copy: str | None = None) -> httpx.Response:
        answer = self.ask(
            "POST",
            "/bookings",
            trip.token,
            copy,
            json=trip.body,
            headers={"Idempotency-Key": trip.key},
        )
        if answer.status_code == 201:
            booking = answer.json()["id"]
            assert self.told.setdefault(trip.key, booking) == booking, "two bookings for one key"
        return answer

    def booked(self) -> tuple[Trip, str]:
        trip = self.trip()
        answer = self.book(trip)
        assert answer.status_code == 201, answer.text
        return trip, answer.json()["id"]

    def accepted(self) -> tuple[Trip, str]:
        """Booked, and accepted by the provider: now it waits for the payment."""
        trip, booking = self.booked()
        answer = self.ask("POST", f"/provider/bookings/{booking}/accept", trip.date["provider"])
        assert answer.status_code == 200, answer.text
        assert answer.json()["status"] == "awaiting_payment"
        return trip, booking

    def open_page(self, trip: Trip, booking: str) -> httpx.Response:
        return self.ask("POST", f"/bookings/{booking}/payment", trip.token)

    def order_of(self, booking: str) -> str:
        """The newest page's number at Paymob."""
        return self.sql(f"""
            SELECT a.gateway_order_id FROM payment_attempts a
            JOIN payments p ON p.id = a.payment_id WHERE p.reference_id = '{booking}'
              AND a.gateway_order_id IS NOT NULL ORDER BY a.id DESC LIMIT 1""")

    def pay(self, order: str, *, success: bool = True) -> dict[str, Any]:
        """The traveler pays on Paymob's page. Returns the message that Paymob will send."""
        paid = {"order": order, "success": success}
        message: dict[str, Any] = self.outside.post("/lab/pay", json=paid).raise_for_status().json()
        return message

    def deliver(self, message: dict[str, Any]) -> httpx.Response:
        """Paymob's message reaches us."""
        return self.ask(
            "POST", "/payments/callbacks/paymob", params={"hmac": message["hmac"]},
            json=message["body"],
        )  # fmt: skip

    def paid(self) -> tuple[Trip, str]:
        trip, booking = self.accepted()
        assert self.open_page(trip, booking).status_code == 200
        assert self.deliver(self.pay(self.order_of(booking))).status_code == 200
        assert self.status(trip, booking) == "accepted"
        return trip, booking

    def status(self, trip: Trip, booking: str) -> str:
        status: str = self.ask("GET", f"/bookings/{booking}", trip.token).json()["status"]
        return status

    def overdue(self, booking: str) -> None:
        """The time to pay is over, for longer than anybody could still be on the page."""
        self.sql(f"""
            UPDATE payment_attempts SET expires_at = now() - interval '2 hours' WHERE payment_id IN
              (SELECT id FROM payments WHERE reference_id = '{booking}');
            UPDATE bookings SET payment_due_at = now() - interval '2 hours'
              WHERE id = '{booking}'""")

    def cancelled(self) -> tuple[Trip, str]:
        """Paid, and cancelled in time: all the money has to go back."""
        trip, booking = self.paid()
        answer = self.ask("POST", f"/bookings/{booking}/cancel", trip.token)
        assert answer.status_code == 200, answer.text
        return trip, booking

    def refund_of(self, booking: str) -> str:
        return self.sql(f"""
            SELECT r.status FROM payment_refunds r JOIN payments p ON p.id = r.payment_id
            WHERE p.reference_id = '{booking}'""")

    # --- the other side -----------------------------------------------------------------

    def record(self) -> dict[str, Any]:
        """What the services outside were asked, and did."""
        found: dict[str, Any] = self.outside.get("/lab").raise_for_status().json()
        return found

    def asked(self, call: str) -> int:
        return int(self.record()["asked"].get(call, 0))

    def logged(self, event: str) -> int:
        """How often the API logged this since it was started."""
        return compose("logs", "--no-log-prefix", *COPIES).stdout.count(f'"{event}"')

    def lose_next(self, call: str, *, after: float = 0) -> None:
        """The next such call does its work, but the answer never arrives."""
        self.outside.post("/lab/next", json={"call": call, "seconds": after}).raise_for_status()

    def tick(self, copy: str | None = None, *, wait: bool = True) -> dict[str, Any]:
        """The scheduled jobs, which live run every 30 minutes."""
        http = self.copies[copy] if copy else self.http
        token = {"Authorization": "Bearer the-jobs-of-the-lab-the-jobs-of-the-lab"}
        answer = http.post("/internal/tick", headers=token)
        if answer.status_code == 429 and wait:
            time.sleep(int(answer.headers["Retry-After"]))
            answer = http.post("/internal/tick", headers=token)
        assert answer.status_code == 200, answer.text
        done: dict[str, Any] = answer.json()
        return done

    # --- afterwards ---------------------------------------------------------------------

    def mend(self) -> None:
        for way in self.ways.values():
            way.mend()
        self.outside.post("/lab/calm").raise_for_status()

    def settled(self) -> bool:
        waiting = """
            SELECT (SELECT count(*) FROM event_outbox WHERE status = 'pending')
              + (SELECT count(*) FROM notification_deliveries
                 WHERE status IN ('pending', 'failed', 'sending'))
              + (SELECT count(*) FROM payment_refunds WHERE status IN ('due', 'sending'))"""
        return self.sql(waiting) == "0"

    def check(self) -> None:
        """The rules that hold after every test, whatever was broken in it."""
        try:
            wait_until("all work is done", self.settled, 5)
        except AssertionError:
            # If the API lost its connection just after saving, nobody told the background work.
            # Live, the next jobs find it, at most 30 minutes later.
            self.tick()
            wait_until("all work is done", self.settled)
        broken = [
            *self._psql("-f", "/lab/rules.sql").splitlines(),
            *self._psql("-f", "/lab/more-rules.sql").splitlines(),
        ]
        assert not broken, broken
        self._check_told()
        record = self.record()
        self._check_money(record)
        self._check_emails(record)

    def _check_told(self) -> None:
        rows = self.sql(
            "SELECT idempotency_key, id FROM bookings WHERE idempotency_key LIKE 'load-%'"
        )
        there = dict(row.split("|") for row in rows.splitlines())
        lost = {key: id_ for key, id_ in self.told.items() if there.get(key) != id_}
        assert not lost, f"visitors were told about these bookings, but they aren't there: {lost}"

    def _check_money(self, record: dict[str, Any]) -> None:
        """Paymob's side against our ledger, payment by payment."""
        theirs: dict[str, int] = {}
        for made in record["transactions"]:
            if made["success"] and not made["has_parent_transaction"]:
                order = str(made["order"])
                kept = made["amount_cents"] - made["refunded_amount_cents"]
                theirs[order] = theirs.get(order, 0) + kept
        rows = self.sql("""
            SELECT p.id, coalesce((SELECT sum(CASE WHEN t.from_account = 'gateway'
                THEN t.amount_minor ELSE -t.amount_minor END) FROM ledger_transfers t
                WHERE t.payment_id = p.id AND 'gateway' IN (t.from_account, t.to_account)), 0),
              (SELECT string_agg(a.gateway_order_id, ',') FROM payment_attempts a
                WHERE a.payment_id = p.id)
            FROM payments p""")
        for row in rows.splitlines():
            payment, ours, orders = row.split("|")
            kept = sum(theirs.pop(order, 0) for order in orders.split(",") if order)
            assert kept == int(ours), f"payment {payment}: Paymob has {kept}, our ledger {ours}"
        assert not any(theirs.values()), f"Paymob has money that we know nothing of: {theirs}"

    def _check_emails(self, record: dict[str, Any]) -> None:
        """Every email that we call sent was sent, and only once. We don't keep the text of a sent
        email, so they are counted for each person."""
        rows = self.sql("""
            SELECT u.email, count(*) FROM notification_deliveries d
            JOIN notifications n ON n.id = d.notification_id
            JOIN users u ON u.id::text = n.recipient_id
            WHERE d.channel = 'email' AND d.status = 'sent' GROUP BY 1""")
        ours = {to: int(count) for to, count in (row.split("|") for row in rows.splitlines())}
        theirs: dict[str, int] = {}
        for email in record["emails"]:
            if email["to"] != "team@example.com":  # alerts don't go through the notifications
                theirs[email["to"]] = theirs.get(email["to"], 0) + 1
        missing = {to: count for to, count in ours.items() if theirs.get(to, 0) < count}
        assert not missing, f"we say these were sent: {missing}"
        more = {to: n - ours.get(to, 0) for to, n in theirs.items() if n > ours.get(to, 0)}
        # Each copy sends one at a time.
        new = sum(more.values()) - sum(self._sent_twice.values())
        if self.maybe_twice and 1 <= new <= len(COPIES):
            self._sent_twice = more
        if more != self._sent_twice:
            found = [e for e in record["emails"] if e["to"] in more]
            raise AssertionError(f"sent more often than we know of: {more}: {found}")


@dataclass
class Try:
    status: int  # 0: no answer
    seconds: float


class Crowd:
    """Visitors who go on booking while something is broken. Each one tries again with the same
    key until it worked, as the website lets them."""

    def __init__(self, lab: Lab, people: int = 4) -> None:
        self.lab = lab
        self.tries: list[Try] = []
        self.gave_up: list[Trip] = []
        self.done = 0
        self._stop = threading.Event()
        self._threads = [threading.Thread(target=self._run, daemon=True) for _ in range(people)]
        self._next = threading.Lock()

    def __enter__(self) -> Self:
        for thread in self._threads:
            thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=90)

    def _run(self) -> None:
        while not self._stop.is_set():
            with self._next:
                trip = self.lab.trip()
            for _ in range(100):
                if self._once(trip):
                    self.done += 1
                    break
                time.sleep(1)
            else:
                self.gave_up.append(trip)
            time.sleep(0.7)

    def _once(self, trip: Trip) -> bool:
        started = time.monotonic()
        try:
            status = self.lab.book(trip).status_code
        except httpx.HTTPError:
            status = 0
        self.tries.append(Try(status, time.monotonic() - started))
        return status == 201

    @property
    def slowest(self) -> float:
        return max(t.seconds for t in self.tries)

    @property
    def answers(self) -> set[int]:
        return {t.status for t in self.tries}
