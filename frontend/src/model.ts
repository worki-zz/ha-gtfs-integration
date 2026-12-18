// Which departures the card shows, and how each one looks. No DOM here.
import type { Departure } from "./types";

export interface Row {
  key: string;
  departure: Departure;
  /** Time shown: expected, or scheduled for a cancelled train. */
  time: Date;
  scheduled: Date;
  departed: boolean;
  late: boolean;
  /** Minutes since the train left (departed rows only). */
  leftMinutes: number;
}

export function rowKey(departure: Departure): string {
  return `${departure.trip_id}|${departure.service_date ?? departure.scheduled_departure}`;
}

export function toRow(departure: Departure, now: number): Row {
  const scheduled = new Date(departure.scheduled_departure);
  const expected = new Date(departure.expected_departure);
  const time = departure.cancelled ? scheduled : expected;
  // Times are whole minutes: the train may leave until the minute is over.
  const departed = time.getTime() + 60000 <= now;
  return {
    key: rowKey(departure),
    departure,
    time,
    scheduled,
    departed,
    late: !departure.cancelled && (departure.delay ?? 0) > 0,
    leftMinutes: Math.max(0, Math.floor((now - time.getTime()) / 60000)),
  };
}

export interface Selection {
  /** Departed trains (only with the earlier trains shown), oldest first. */
  past: Row[];
  /** Trains still to leave, after the hide filter, at most ``count``. */
  upcoming: Row[];
  /** The train after the last upcoming one (for "then" on the compact card). */
  following?: Row;
}

/**
 * Pick the rows of the card from every known departure.
 *
 * @param pastMinutes departed trains are shown this far back (0: none)
 * @param recentMinutes trains that left this recently are shown and count
 *   towards ``count``
 * @param hideWithin trains leaving sooner than this many minutes are hidden
 * @param keep trains already shown as still to leave: without earlier trains,
 *   the last of them that left stays (grey) instead of disappearing
 */
export function selectRows(
  departures: Departure[],
  now: number,
  count: number,
  hideWithin: number,
  pastMinutes: number,
  keep: ReadonlySet<string> = new Set(),
  recentMinutes = 0,
): Selection {
  const seen = new Set<string>();
  const rows: Row[] = [];
  for (const departure of departures) {
    const row = toRow(departure, now);
    if (!seen.has(row.key)) {
      seen.add(row.key);
      rows.push(row);
    }
  }
  rows.sort((a, b) => a.time.getTime() - b.time.getTime());
  const departed = rows.filter((row) => row.departed);
  // Departed trains of the window, and the last train already shown as
  // still to leave (or the person's own) even when it left earlier.
  const kept = departed.filter((row) => keep.has(row.key)).slice(-1);
  const recent = departed.filter((row) => row.leftMinutes <= recentMinutes || kept.includes(row));
  const past = departed.filter(
    (row) => (pastMinutes > 0 && row.leftMinutes <= pastMinutes) || recent.includes(row),
  );
  const ahead = rows.filter(
    (row) => !row.departed && row.time.getTime() - now >= hideWithin * 60000,
  );
  // Trains that just left count towards the number of trains shown.
  const shown = Math.max(1, count - recent.length);
  return { past, upcoming: ahead.slice(0, shown), following: ahead[shown] };
}

// Realtime data counts as live until the normal refresh interval plus this
// (a refresh takes a few seconds after the interval is over).
const LIVE_GRACE = 60 * 1000;

/**
 * Whether a route's realtime data is fresh (``attributes`` of its Next
 * departure sensor): not older than the feed's normal interval.
 */
export function isLive(attributes: Record<string, unknown> | undefined, now: number): boolean {
  const updated = attributes?.realtime_updated as string | null | undefined;
  if (!updated) return false;
  const interval = Number(attributes?.normal_interval ?? 5) * 60 * 1000;
  return now - new Date(updated).getTime() <= interval + LIVE_GRACE;
}

/** "Updated ... ago" in seconds, minutes or hours. */
export function age(updated: string | null | undefined, now: number) {
  if (!updated) return undefined;
  const seconds = Math.max(0, Math.round((now - new Date(updated).getTime()) / 1000));
  if (seconds < 60) return { unit: "sec" as const, n: seconds };
  if (seconds < 3600) return { unit: "min" as const, n: Math.floor(seconds / 60) };
  return { unit: "hour" as const, n: Math.floor(seconds / 3600) };
}

/** A GTFS colour (hex without #) as CSS, or undefined. */
export function gtfsColor(value: string | null | undefined): string | undefined {
  return value && /^[0-9a-fA-F]{6}$/.test(value) ? `#${value}` : undefined;
}

/**
 * Text of a line badge: the line, and for a line without a number (MÁV "Sz")
 * also the train's number.
 */
export function badgeText(departure: { line: string; train: string }): { line: string; number?: string } {
  const line = departure.line || departure.train;
  if (/\d/.test(line)) return { line };
  const number = departure.train.match(/\d+/)?.[0];
  return number ? { line, number } : { line };
}
