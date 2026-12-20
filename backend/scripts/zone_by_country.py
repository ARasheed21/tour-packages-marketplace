"""Print the time zone of each country that has exactly one, from the tzdata package.

Migration 0016 inlines this output, so it never depends on the installed tzdata version.
Countries with several zones (US, Russia, Brazil, ...) are left out: their tours start in UTC
and the provider is asked to check the zone.

    uv run python scripts/zone_by_country.py
"""

import importlib.resources
from collections import defaultdict


def zone_by_country() -> dict[str, str]:
    table = importlib.resources.files("tzdata") / "zoneinfo" / "zone.tab"
    zones: dict[str, set[str]] = defaultdict(set)
    for line in table.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        country, _, zone = line.split("\t")[:3]
        zones[country].add(zone)
    return {country: next(iter(z)) for country, z in sorted(zones.items()) if len(z) == 1}


def main() -> None:
    import tzdata  # type: ignore[import-untyped]

    print(f"# tzdata {tzdata.IANA_VERSION}")
    for country, zone in zone_by_country().items():
        print(f'    ("{country}", "{zone}"),')


if __name__ == "__main__":
    main()
