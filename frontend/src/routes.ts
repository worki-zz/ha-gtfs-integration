// The routes of a card, their colours, and which one fits where the person
// is. No DOM here.
import type { CardConfig, HassEntity, HomeAssistant, RouteItem } from "./types";

/** Colours given to routes without one, in order (HA colour names). */
export const ROUTE_COLORS = [
  "purple",
  "orange",
  "teal",
  "pink",
  "indigo",
  "cyan",
  "brown",
  "lime",
  "deep-orange",
  "blue-grey",
];

// Home Assistant's named colours (as the tile card's colour picker gives).
const THEME_COLORS = new Set([
  "primary",
  "accent",
  "disabled",
  "inactive",
  "red",
  "pink",
  "purple",
  "deep-purple",
  "indigo",
  "blue",
  "light-blue",
  "cyan",
  "teal",
  "green",
  "light-green",
  "lime",
  "yellow",
  "amber",
  "orange",
  "deep-orange",
  "brown",
  "light-grey",
  "grey",
  "dark-grey",
  "blue-grey",
  "black",
  "white",
]);

/** A colour name or CSS colour as CSS. */
export function cssColor(color: string): string {
  return THEME_COLORS.has(color) ? `var(--${color}-color)` : color;
}

/** The routes of a card: ``routes``, or the single ``entity``. */
export function routeItems(config: CardConfig): RouteItem[] {
  if (Array.isArray(config.routes) && config.routes.length) {
    return config.routes
      .map((item) => (typeof item === "string" ? { entity: item } : item))
      .filter((item): item is RouteItem => !!item && typeof item.entity === "string");
  }
  return config.entity ? [{ entity: config.entity, title: config.title }] : [];
}

/** The avatar colour of a route (CSS), or undefined for the theme's default. */
export function routeColor(items: RouteItem[], index: number): string | undefined {
  const item = items[index];
  if (item?.color) return cssColor(item.color);
  if (items.length < 2) return undefined;
  return cssColor(ROUTE_COLORS[index % ROUTE_COLORS.length]);
}

/** The followed person: the card's ``person``, or the logged-in user's. */
export function personOf(hass: HomeAssistant, config: CardConfig): string | undefined {
  if (config.person) return config.person;
  const user = hass.user?.id;
  if (!user) return undefined;
  return Object.values(hass.states).find(
    (stateObj) => stateObj?.entity_id.startsWith("person.") && stateObj.attributes.user_id === user,
  )?.entity_id;
}

export interface Travel {
  state: string;
  /** The route's stations (idle: the route with the nearest origin). */
  origin?: string;
  destination?: string;
  /** trip_id|service_date of the train the person is on. */
  trainKey?: string;
  arrival?: string;
}

function isTravelSensor(stateObj: HassEntity | undefined, person: string): stateObj is HassEntity {
  return (
    !!stateObj &&
    stateObj.entity_id.startsWith("sensor.") &&
    stateObj.attributes.person === person &&
    "since" in stateObj.attributes
  );
}

/** The person's travel state (a busy feed wins over an idle one). */
export function findTravel(hass: HomeAssistant, person: string | undefined): Travel | undefined {
  if (!person) return undefined;
  const sensors = Object.values(hass.states).filter((stateObj) => isTravelSensor(stateObj, person));
  const sensor = sensors.find((stateObj) => stateObj?.state !== "idle") ?? sensors[0];
  if (!sensor) return undefined;
  const attributes = sensor.attributes;
  const train = attributes.train as Record<string, unknown> | null | undefined;
  // A followed route or train wins over the location (except on board);
  // idle: the route whose origin station is the nearest.
  const followed = [attributes.following, attributes.following_route]
    .map((value) => value as Record<string, unknown> | null | undefined)
    .find((value) => !!value?.origin);
  const route =
    followed && sensor.state !== "on_train"
      ? followed
      : sensor.state === "idle"
        ? ((attributes.nearest as Record<string, unknown> | null | undefined) ?? {})
        : attributes;
  return {
    state: sensor.state,
    origin: route.origin as string | undefined,
    destination: route.destination as string | undefined,
    trainKey: train?.trip_id ? `${String(train.trip_id)}|${String(train.service_date ?? "")}` : undefined,
    arrival: train?.expected_arrival as string | undefined,
  };
}

/** trip_id|service_date of the train the person follows, if any. */
export function findFollowed(hass: HomeAssistant, person: string | undefined): string | undefined {
  if (!person) return undefined;
  for (const stateObj of Object.values(hass.states)) {
    if (!isTravelSensor(stateObj, person)) continue;
    const following = stateObj.attributes.following as Record<string, unknown> | null | undefined;
    if (following?.trip_id) return `${String(following.trip_id)}|${String(following.service_date ?? "")}`;
  }
  return undefined;
}

/** origin|destination of the route the person follows without a train, if any. */
export function findFollowedRoute(hass: HomeAssistant, person: string | undefined): string | undefined {
  if (!person) return undefined;
  for (const stateObj of Object.values(hass.states)) {
    if (!isTravelSensor(stateObj, person)) continue;
    const route = stateObj.attributes.following_route as Record<string, unknown> | null | undefined;
    if (route?.origin) return `${String(route.origin)}|${String(route.destination ?? "")}`;
  }
  return undefined;
}

/** The route of the travel state among the card's routes, if any. */
export function travelIndex(hass: HomeAssistant, items: RouteItem[], travel: Travel | undefined): number {
  if (!travel?.origin) return -1;
  return items.findIndex((item) => {
    const attributes = hass.states[item.entity]?.attributes;
    return attributes?.origin === travel.origin && attributes?.destination === travel.destination;
  });
}
