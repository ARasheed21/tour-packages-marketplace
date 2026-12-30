"""Turns what lab.py measured into a page and a graph."""

import statistics
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any

import results

Found = dict[str, Any]  # as saved in the .json file
NAMES = {"old": "Before", "new": "After", "one": "One copy", "two": "Two copies"}
KEEPS = 0.7
NORMAL_AGAIN = 30


def write(name: str, found: Found) -> tuple[str, str | None]:
    """The page in Markdown, and the graph in SVG if there is anything to draw."""
    lines = [f"# Load test: {name}", "", _machine(found), ""]
    failed = failures(name, found)
    lines += [f"**Not passed:** {f}" for f in failed] or ["**Passed.**"]
    lines.append("")
    if name == "short":
        lines += _table(_MIXED, [_mixed([found["mixed"]])], [f"{found['rate']} a second"])
        lines += ["", *_places({"This version": [found["last_places"]]})]
        return "\n".join(lines), None
    if name == "soak":
        lines += _soak(found["soak"])
        return "\n".join(lines), None
    images = [i for i in NAMES if i in found]
    lines += [f"![Good answers and waiting time at each rate]({name}.svg)", ""]
    lines += _limits(found, images)
    for image in images:
        title = f"## {_name(images, image)}: more and more requests"
        lines += ["", title, "", *_steps(found[image]["steps"], 30 if image == "two" else 15)]
    lines += ["", f"## A minute with {found['rate']} requests a second", ""]
    mixed = [_mixed(found[i]["mixed"]) for i in images]
    lines += _table(_MIXED, mixed, [_name(images, i) for i in images])
    lines += ["", *_places({_name(images, i): found[i]["last_places"] for i in images})]
    if name == "copies":
        lines += ["", *_counting(found["counting"])]
        return "\n".join(lines) + "\n", graph(found, images)
    lines += ["", f"## Five times {found['rate'] // 2} requests a second for 30 seconds", ""]
    for image in images:
        again = results.median(found[image]["spike"])
        told = "not normal again within a minute" if again is None else f"{again:.0f} s"
        lines.append(f"- {_name(images, image)}: normal again after {told}")
    return "\n".join(lines) + "\n", graph(found, images)


def failures(name: str, found: Found) -> list[str]:
    """What the new code had to do and didn't, as in the design's table of tests."""
    if name == "soak":
        soak = found["soak"]
        return [
            *_slow([soak["step"]]),
            *(["Memory grew by 10% or more."] if soak["growth"] >= 0.10 else []),
        ]
    if name == "short":
        return [*_slow([found["mixed"]]), *_unfair([found["last_places"]])]
    new = found["two" if name == "copies" else "new"]
    out = [*_slow(new["mixed"]), *_unfair(new["last_places"])]
    runs = [[_step(load["step"]) for load in run] for run in new["steps"]]
    if statistics.median(results.kept(run) for run in runs) < KEEPS:
        out.append(f"Far above the limit less than {KEEPS:.0%} of the good answers are left.")
    if name == "copies":
        return out
    again = results.median(new["spike"])
    if again is None or again > NORMAL_AGAIN:
        out.append(f"After the peak it took more than {NORMAL_AGAIN} seconds to be normal again.")
    return out


def _slow(runs: Sequence[Found]) -> list[str]:
    good = sum(run["meets_targets"] for run in runs)
    if good > len(runs) / 2:
        return []
    return [f"The targets were missed at {runs[0]['rate']} requests a second."]


def _unfair(runs: Sequence[Found]) -> list[str]:
    if all(run["sold"] == 10 and run["refused"] == 190 for run in runs):
        return []
    return ["The last 10 places: not everybody got the right answer."]


def _name(images: Sequence[str], image: str) -> str:
    return NAMES[image] if len(images) > 1 else "This version"


def _machine(found: Found) -> str:
    machine = found["machine"]
    return (
        f"Commit {machine['commit']}, on {machine['cpus']} CPUs ({machine['cpu']}). The API has "
        f"one of them and 0.5 GB. Every answer of the database takes "
        f"{machine['delay_ms']} ms longer. "
        f"k6 itself used {found['k6_cpu']:.0f}% of a CPU at its busiest. "
        "Compare only numbers of the same report: another machine gives others."
    )


def _step(saved: Found) -> results.Step:
    return results.Step(**saved)


def _ms(seconds: float | None) -> str:
    return "none" if seconds is None else f"{seconds * 1000:,.0f} ms"


def _table(head: Sequence[str], rows: Sequence[Sequence[str]], names: Sequence[str]) -> list[str]:
    lines = [f"| {' | '.join(['', *head])} |", "|" + " --- |" * (len(head) + 1)]
    return lines + [
        f"| {' | '.join([name, *row])} |" for name, row in zip(names, rows, strict=True)
    ]


# --- a fixed rate ----------------------------------------------------------------------------

_MIXED = (
    "Half of the pages within",
    "95% within",
    "Refused",
    "Broken",
    "Unexpected",
    "Sent on time",
    "Within the targets",
)


def _mixed(runs: Sequence[Found]) -> list[str]:
    steps = [_step(s) for s in runs]
    return [
        _ms(results.median([s.p50 for s in steps])),
        _ms(results.median([s.p95 for s in steps])),
        f"{statistics.median(s.refused for s in steps):.1%}",
        f"{statistics.median(s.broken for s in steps):.1%}",
        f"{statistics.median(s.unexpected for s in steps):.1%}",
        f"{statistics.median(s.on_time for s in steps):.0%}",
        f"{sum(s.meets_targets for s in steps)} of {len(steps)} runs",
    ]


def _places(by_name: dict[str, list[Found]]) -> list[str]:
    lines = ["## 200 people want the last 10 places", ""]
    for name, runs in by_name.items():
        sold = sorted({r["sold"] for r in runs})
        busy = max(r["unanswered"] for r in runs)
        half = statistics.median(r["waited_p50"] for r in runs)
        longest = statistics.median(r["waited_max"] for r in runs)
        lines.append(
            f"- {name}: {' or '.join(map(str, sold))} sold, {busy} people without an answer. "
            f"Half waited {half:.1f} s or less, the last one {longest:.1f} s."
        )
    return lines


def _counting(found: Found) -> list[str]:
    return [
        "## Counting for all copies together",
        "",
        "Two copies count in the database, and the one copy above counted in its memory.",
        "",
        f"- A sign-in's two limits take {found['ms']:.0f} ms, in one statement.",
        f"- The three connections of one copy count {found['per_second']:.0f} sign-ins a second.",
        f"- Each sign-in costs the database {found['db_ms']:.2f} ms of its CPU.",
    ]


def _soak(soak: Found) -> list[str]:
    step, memory = _step(soak["step"]), soak["memory"]
    return [
        f"{len(memory)} minutes of {step.rate:.0f} requests a second.",
        "",
        *_table(_MIXED, [_mixed([soak["step"]])], ["All of it"]),
        "",
        f"Memory: {memory[0]:.0f} MB in the first minute, {memory[-1]:.0f} MB in the last one. "
        f"The last third had {soak['growth']:+.1%} compared with the middle one.",
        "",
        "Every minute, in MB: " + " ".join(f"{m:.0f}" for m in memory),
    ]


# --- more and more ---------------------------------------------------------------------------


def _rates(runs: Sequence[Sequence[Found]]) -> list[list[Found]]:
    """The same step of every run, together."""
    return [list(step) for step in zip(*runs, strict=True)]


def _middle(step: Sequence[Found], of: Callable[[Found], float | None]) -> float | None:
    return results.median([of(run) for run in step])


def _good(run: Found) -> float:
    return float(run["step"]["good_per_second"])


def _p95(run: Found) -> float | None:
    value: float | None = run["step"]["p95"]
    return value


def _value(value: float | None, unit: str) -> str:
    return "none" if value is None else f"{value:.0f}{unit}"


def _steps(runs: Sequence[Sequence[Found]], connections: int = 15) -> list[str]:
    head = ("Good answers a second", "95% of pages within", "Refused", "Broken", "Unexpected",
            "Sent on time", "CPU of each copy", "CPU of the database",
            "Connections in use")  # fmt: skip
    rows, names = [], []
    for step in _rates(runs):
        names.append(f"{step[0]['step']['rate']:.0f} a second")
        shares = (statistics.median(r["step"][name] for r in step)
                  for name in ("refused", "broken", "unexpected", "on_time"))  # fmt: skip
        rows.append(
            [
                f"{_middle(step, _good):.1f}",
                _ms(_middle(step, _p95)),
                *(f"{share:.1%}" for share in shares),
                _value(_middle(step, lambda r: r["api_cpu"]), "%"),
                _value(_middle(step, lambda r: r["db_cpu"]), "%"),
                _value(_middle(step, lambda r: r["connections"]), f" of {connections}"),
            ]
        )
    return _table(head, rows, names)


def _limits(found: Found, images: Sequence[str]) -> list[str]:
    lines: list[str] = []
    limits: list[list[float]] = []
    for image in images:
        runs = [[_step(load["step"]) for load in run] for run in found[image]["steps"]]
        each = [results.limit_of(run) for run in runs]
        limits.append(each)
        kept = statistics.median(results.kept(run) for run in runs)
        all_runs = ", ".join(f"{e:.0f}" for e in each)
        lines.append(
            f"- {_name(images, image)}: within the targets up to "
            f"**{statistics.median(each):.0f} requests a second** (the runs: {all_runs}). "
            f"Far above it, {kept:.0%} of the best number of good answers is left."
        )
    if len(limits) == 2:
        lines.append(f"- The limit: {results.compare_limits(*limits)}.")
        old, new = (results.median([s["p95"] for s in found[i]["mixed"]]) for i in images)
        if old is not None and new is not None:
            first, second = (_name(images, i).lower() for i in images)
            lines.append(
                f"- 95% within, at {found['rate']} a second: "
                f"{_ms(old)} {first}, {_ms(new)} {second} ({results.compare(old, new)})."
            )
    return lines


# --- the graph -------------------------------------------------------------------------------

_INK, _QUIET, _GRID = "#191919", "#666666", "#e7e7e7"
_COLORS = {"old": "#f47230", "new": "#257de0", "one": "#f47230", "two": "#257de0"}
_WIDTH, _LEFT, _RIGHT, _HIGH = 760, 62, 90, 200
_MOST_MS = 2000.0


def _text(x: float, y: float, text: str, *, anchor: str = "start", ink: str = _QUIET,
          size: int = 12, weight: int = 400) -> str:  # fmt: skip
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" fill="{ink}" '
        f'font-size="{size}" font-weight="{weight}">{text}</text>'
    )


def _panel(top: float, title: str, most_x: float, ticks: Sequence[float], unit: str,
           lines: Sequence[tuple[str, str, Sequence[tuple[float, float]]]],
           limit: tuple[float, str] | None = None) -> list[str]:  # fmt: skip
    """One graph. A value above the highest tick is drawn at the edge."""
    wide, most = _WIDTH - _LEFT - _RIGHT, max(ticks)

    def x(rate: float) -> float:
        return _LEFT + rate / most_x * wide

    def y(value: float) -> float:
        return top + _HIGH - min(value, most) / most * _HIGH

    out = [_text(_LEFT, top - 14, title, ink=_INK, size=13, weight=600)]
    for tick in ticks:
        out.append(
            f'<line x1="{_LEFT}" x2="{_WIDTH - _RIGHT}" y1="{y(tick):.1f}" y2="{y(tick):.1f}" '
            f'stroke="{_GRID}"/>'
        )
        out.append(_text(_LEFT - 8, y(tick) + 4, f"{tick:,.0f}{unit}", anchor="end"))
    for rate in range(0, int(most_x) + 1, 10 if most_x <= 100 else 20):
        out.append(_text(x(rate), top + _HIGH + 18, str(rate), anchor="middle"))
    if limit is not None:
        value, name = limit
        out.append(
            f'<line x1="{_LEFT}" x2="{_WIDTH - _RIGHT}" y1="{y(value):.1f}" y2="{y(value):.1f}" '
            f'stroke="{_QUIET}" stroke-width="1.5" stroke-dasharray="6 4"/>'
        )
        out.append(_text(_WIDTH - _RIGHT + 8, y(value) + 4, name))
    for _, color, points in lines:
        path = " ".join(f"{x(a):.1f},{y(b):.1f}" for a, b in points)
        out.append(
            f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="2" '
            'stroke-linejoin="round" stroke-linecap="round"/>'
        )
        out += [
            f'<circle cx="{x(a):.1f}" cy="{y(b):.1f}" r="4" fill="{color}" stroke="#ffffff" '
            'stroke-width="2"/>'
            for a, b in points
        ]
    return out


def _round(highest: float) -> list[float]:
    step = next(s for s in (5, 10, 20, 25, 50, 100, 200, 500) if highest / s <= 5)
    count = int(highest // step) + 1
    return [step * i for i in range(count + 1)]


def graph(found: Found, images: Sequence[str]) -> str:
    """Good answers and the 95th percentile, one above the other over the same rates. Two scales on
    one graph would show a crossing that means nothing."""
    good, waits = [], []
    for image in images:
        steps = _rates(found[image]["steps"])
        rates = [float(step[0]["step"]["rate"]) for step in steps]
        name, color = _name(images, image), _COLORS[image]
        good.append(
            (
                name,
                color,
                [(r, _middle(s, _good) or 0.0) for r, s in zip(rates, steps, strict=True)],
            )
        )
        p95 = [_middle(s, _p95) for s in steps]
        # Without one good page there is no time to draw: it counts as the longest.
        waits.append((name, color, [(r, _MOST_MS if p is None else p * 1000)
                                    for r, p in zip(rates, p95, strict=True)]))  # fmt: skip
    most_x = max(a for _, _, points in good for a, _ in points)
    highest = max(b for _, _, points in good for _, b in points)
    second = 100 + _HIGH + 86
    height = second + _HIGH + 52
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_WIDTH} {height}" '
        f'width="{_WIDTH}" height="{height}" role="img" font-family="system-ui, sans-serif" '
        'aria-label="Good answers a second and waiting time, by requests a second">',
        f'<rect width="{_WIDTH}" height="{height}" fill="#ffffff"/>',
        _text(
            _LEFT,
            28,
            "How the API copes with more and more requests",
            ink=_INK,
            size=16,
            weight=600,
        ),
    ]
    if len(images) > 1:
        at = float(_LEFT)
        for name, color, _ in good:
            out.append(
                f'<line x1="{at}" x2="{at + 18}" y1="49" y2="49" stroke="{color}" '
                'stroke-width="2"/>'
            )
            out.append(_text(at + 24, 53, name))
            at += 90
    out += _panel(100, "Good answers a second", most_x, _round(highest), "", good)
    title = f"95% of tour lists and tour pages came within (ms, cut off at {_MOST_MS:,.0f})"
    target = (results.TARGET_SECONDS * 1000, "target 500")
    out += _panel(second, title, most_x, [0, 500, 1000, 1500, 2000], "", waits, target)
    out.append(
        _text(
            _LEFT + (_WIDTH - _LEFT - _RIGHT) / 2,
            height - 14,
            "Requests sent each second",
            anchor="middle",
        )
    )
    return "\n".join([*out, "</svg>"]) + "\n"


# --- the profile -----------------------------------------------------------------------------


def profile(raw: str) -> str:
    """What py-spy saw. For each function: how often it was running itself, and how often it or
    something it had called was."""
    own: Counter[str] = Counter()
    below: Counter[str] = Counter()
    every = 0
    for line in raw.splitlines():
        stack, _, count = line.rpartition(" ")
        frames = [frame.rsplit(":", 1)[0] for frame in stack.split(";")]
        every += int(count)
        own[frames[-1]] += int(count)
        for frame in set(frames):
            below[frame] += int(count)
    lines = [f"{every} samples"]
    for title, counted in (("Itself", own), ("With what it called", below)):
        lines += ["", title]
        lines += [f"{n / every:6.1%}  {frame}" for frame, n in counted.most_common(60)]
    return "\n".join(lines)
