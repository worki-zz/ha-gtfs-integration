// Pure: the rows of the train details dialog.
import type { TrainStop } from "./types";

/** Stops shown by default at most (boarding to alighting). */
export const MAX_STOPS = 5;

export interface StopItem {
  kind: "stop";
  index: number;
  stop: TrainStop;
  /** Expected time (scheduled when cancelled or without realtime data). */
  time: Date | null;
  key: boolean;
  passed: boolean;
  /** The train is between this stop and the next. */
  trainHere: boolean;
  /** The rail above and below the stop is travelled. */
  travelledAbove: boolean;
  travelledBelow: boolean;
  first: boolean;
  last: boolean;
}

export type ToggleKind = "earlier" | "hide_earlier" | "middle" | "more" | "fewer";

export interface ToggleItem {
  kind: "toggle";
  toggle: ToggleKind;
  count: number;
  /** The rail around the toggle is travelled. */
  travelled: boolean;
  /** The train is at one of the hidden stops: shown below the toggle. */
  trainHere: boolean;
}

export type Item = StopItem | ToggleItem;

export interface Expanded {
  earlier: boolean;
  middle: boolean;
  more: boolean;
}

function when(value: string | null): Date | null {
  return value ? new Date(value) : null;
}

/** Time the train leaves a stop (or reaches it, at the last one). */
export function stopTime(stop: TrainStop, live: boolean): Date | null {
  return live
    ? when(stop.expected_departure ?? stop.expected_arrival)
    : when(stop.scheduled_departure ?? stop.scheduled_arrival);
}

/**
 * Where the train is: the last stop it left (-1 before the first, or
 * unknown). After the last stop's arrival it is the last stop.
 */
export function trainPosition(stops: TrainStop[], now: number, live: boolean): number {
  if (!live) return -1;
  let position = -1;
  stops.forEach((stop, index) => {
    const left =
      index === stops.length - 1
        ? when(stop.expected_arrival ?? stop.expected_departure)
        : when(stop.expected_departure ?? stop.expected_arrival);
    if (left && left.getTime() <= now) position = index;
  });
  return position;
}

export function trainItems(
  stops: TrainStop[],
  board: number,
  alight: number,
  position: number,
  expanded: Expanded,
  live: boolean,
  cancelled: boolean,
): Item[] {
  if (!stops.length) return [];
  const lastIndex = stops.length - 1;
  // A single earlier stop is shown too when it still fits.
  const defaultFirst = board === 1 && alight - board + 2 <= MAX_STOPS ? 0 : board;
  const first = expanded.earlier ? 0 : defaultFirst;
  const last = expanded.more ? lastIndex : alight;
  // Many stops between boarding and alighting: only the two ends.
  const between = alight - board - 1;
  const collapse = !expanded.middle && alight - board + 1 > MAX_STOPS;
  const travelled = (index: number) => index <= position;

  const stopItem = (index: number): StopItem => ({
    kind: "stop",
    index,
    stop: stops[index],
    time: stopTime(stops[index], live && !cancelled),
    key: index === board || index === alight,
    passed: travelled(index),
    trainHere: index === position && index < lastIndex,
    travelledAbove: index > 0 && travelled(index - 1),
    travelledBelow: index < lastIndex && travelled(index),
    first: index === 0,
    last: index === lastIndex,
  });

  const items: Item[] = [];
  if (first > 0) {
    items.push({
      kind: "toggle",
      toggle: "earlier",
      count: first,
      travelled: position >= 0,
      trainHere: position >= 0 && position < first,
    });
  } else if (expanded.earlier && defaultFirst > 0) {
    items.push({ kind: "toggle", toggle: "hide_earlier", count: 0, travelled: false, trainHere: false });
  }
  for (let index = first; index <= last; index++) {
    if (collapse && index > board && index < alight) {
      if (index === board + 1) {
        items.push({
          kind: "toggle",
          toggle: "middle",
          count: between,
          travelled: travelled(board),
          trainHere: position > board && position < alight - 1,
        });
      }
      continue;
    }
    items.push(stopItem(index));
  }
  if (last < lastIndex) {
    items.push({
      kind: "toggle",
      toggle: "more",
      count: lastIndex - last,
      travelled: travelled(last),
      trainHere: false,
    });
  } else if (expanded.more && alight < lastIndex) {
    items.push({ kind: "toggle", toggle: "fewer", count: 0, travelled: false, trainHere: false });
  }
  return items;
}

/** Delay shown in the header: at boarding before the train left it, then at alighting. */
export function headerDelay(
  stops: TrainStop[],
  board: number,
  alight: number,
  position: number,
): number | null {
  const stop = position >= board ? stops[alight] : stops[board];
  return stop?.delay ?? null;
}
