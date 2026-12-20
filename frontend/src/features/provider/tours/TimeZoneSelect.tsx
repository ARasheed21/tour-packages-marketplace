import type { UseFormRegisterReturn } from "react-hook-form";

import { Select } from "@/components/ui/select";
import { browserZone, zoneLabel } from "@/lib/format";

/** Every zone the browser knows. "UTC" is missing from some lists, so it is added. */
function allZones(): string[] {
  const zones = Intl.supportedValuesOf("timeZone");
  return zones.includes("UTC") ? zones : [...zones, "UTC"];
}

/**
 * The IANA time zone where a tour happens. The browser's own zone comes first, because a
 * provider usually works where the tour is. Once a tour has a zone it can change, not go.
 */
export function TimeZoneSelect({
  current,
  registration,
  ...aria
}: {
  current: string | null;
  registration: UseFormRegisterReturn;
}) {
  const zones = allZones();
  const mine = browserZone();
  const first = [...new Set([current, mine].filter((zone): zone is string => !!zone))];
  return (
    <Select {...aria} {...registration}>
      {current ? null : <option value="">Choose a time zone</option>}
      <optgroup label="Suggested">
        {first.map((zone) => (
          <option key={zone} value={zone}>
            {zoneLabel(zone)}
          </option>
        ))}
      </optgroup>
      <optgroup label="All time zones">
        {zones
          .filter((zone) => !first.includes(zone))
          .map((zone) => (
            <option key={zone} value={zone}>
              {zoneLabel(zone)}
            </option>
          ))}
      </optgroup>
    </Select>
  );
}
