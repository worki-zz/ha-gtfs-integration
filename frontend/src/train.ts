// Pure: the rows of the train details dialog.
import type { TrainStop } from "./types";

/** Stops between boarding and alighting shown without collapsing. */
export const MAX_BETWEEN = 5;
/** Earlier or later stops hidden behind a toggle only from this many. */
export const MIN_GROUP = 2;
/** In between, only runs longer than this are hidden. */
export const MIN_HIDDEN = 2;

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
  /** The train is at one of the hidden stops: shown in place of the chevron. */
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
export function stopTime(stop: TrainStop, live: boolean, arrival = false): Date | null {
  if (arrival) {
    return live
      ? when(stop.expected_arrival ?? stop.expected_departure)
      : when(stop.scheduled_arrival ?? stop.scheduled_departure);
  }
  return live
    ? when(stop.expected_departure ?? stop.expected_arrival)
    : when(stop.scheduled_departure ?? stop.scheduled_arrival);
}

/** Minutes late arriving at a stop (from the expected and scheduled arrival). */
export function arrivalDelay(stop: TrainStop): number | null {
  const expected = when(stop.expected_arrival);
  const scheduled = when(stop.scheduled_arrival);
  if (!expected || !scheduled) return stop.delay ?? null;
  return Math.round((expected.getTime() - scheduled.getTime()) / 60000);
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
  const travelled = (index: number) => index <= position;

  const stopItem = (index: number): StopItem => ({
    kind: "stop",
    index,
    stop: stops[index],
    // After boarding: when the train arrives (where one could get off).
    time: stopTime(stops[index], live && !cancelled, index > board),
    key: index === board || index === alight,
    passed: travelled(index),
    trainHere: index === position && index < lastIndex,
    // The rail is blue down to the train, which sits between two stops.
    travelledAbove: index > 0 && travelled(index),
    travelledBelow: index < lastIndex && travelled(index),
    first: index === 0,
    last: index === lastIndex,
  });
  const toggle = (kind: ToggleKind, start: number, end: number): ToggleItem => ({
    kind: "toggle",
    toggle: kind,
    count: end - start + 1,
    // The rail runs below the chevron for earlier stops, above it for later ones.
    travelled: kind === "more" ? position >= start : position > end,
    trainHere: position >= start && position <= end,
  });

  // Hidden by default: the stops before the one before boarding and after
  // alighting (a single one is shown instead of a toggle), and, with many
  // stops in between, runs of more than MIN_HIDDEN of those.
  const hiddenEarlier = !expanded.earlier && board - 1 >= MIN_GROUP ? board - 1 : 0;
  const hiddenLater = !expanded.more && lastIndex - alight >= MIN_GROUP ? lastIndex - alight : 0;
  const hidden = new Set<number>();
  if (!expanded.middle && alight - board - 1 > MAX_BETWEEN) {
    const shown = new Set([board, alight]);
    if (position >= board && position < alight) {
      shown.add(position);
      shown.add(position + 1);
    }
    let run: number[] = [];
    for (let index = board + 1; index <= alight; index++) {
      if (!shown.has(index)) {
        run.push(index);
        continue;
      }
      if (run.length > MIN_HIDDEN) run.forEach((i) => hidden.add(i));
      run = [];
    }
  }

  const items: Item[] = [];
  if (hiddenEarlier) {
    items.push(toggle("earlier", 0, hiddenEarlier - 1));
  } else if (expanded.earlier && board - 1 >= MIN_GROUP) {
    items.push({ kind: "toggle", toggle: "hide_earlier", count: 0, travelled: false, trainHere: false });
  }
  const last = lastIndex - hiddenLater;
  for (let index = hiddenEarlier; index <= last; index++) {
    if (hidden.has(index)) {
      if (!hidden.has(index - 1)) {
        let end = index;
        while (hidden.has(end + 1)) end++;
        items.push(toggle("middle", index, end));
      }
      continue;
    }
    const previous = items[items.length - 1];
    const item = stopItem(index);
    // The train is still at the hidden stops above: not on the rail yet.
    if (previous?.kind === "toggle" && previous.trainHere) item.travelledAbove = false;
    items.push(item);
  }
  if (hiddenLater) {
    items.push(toggle("more", last + 1, lastIndex));
  } else if (expanded.more && lastIndex - alight >= MIN_GROUP) {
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
  if (position >= board) return stops[alight] ? arrivalDelay(stops[alight]) : null;
  return stops[board]?.delay ?? null;
}
