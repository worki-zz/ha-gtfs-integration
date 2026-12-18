// The parts of Home Assistant's frontend objects the card uses.

export interface HassEntity {
  entity_id: string;
  state: string;
  attributes: Record<string, unknown>;
  last_updated: string;
}

export interface HassEntityEntry {
  entity_id: string;
  device_id?: string | null;
  platform?: string;
  translation_key?: string | null;
}

export interface HassDevice {
  id: string;
  name?: string | null;
  name_by_user?: string | null;
}

export interface HomeAssistant {
  states: Record<string, HassEntity | undefined>;
  entities: Record<string, HassEntityEntry | undefined>;
  devices: Record<string, HassDevice | undefined>;
  locale: { language: string; time_format?: string; time_zone?: string };
  config: { time_zone: string };
  language: string;
  user?: { id: string; name?: string };
  callService(domain: string, service: string, data?: Record<string, unknown>): Promise<unknown>;
  callWS<T>(message: Record<string, unknown>): Promise<T>;
}

/** One route of a card. */
export interface RouteItem {
  entity: string;
  title?: string;
  color?: string;
}

export interface CardConfig {
  type: string;
  /** Routes of the card, first is the default. */
  routes?: RouteItem[];
  /** Show the route the person is travelling on. */
  follow_location?: boolean;
  /** Person followed; the logged-in user's person if empty. */
  person?: string;
  /** Background of the train the person is on. */
  highlight_color?: string;
  train_color?: string;
  /** A single route (before 0.5). */
  entity?: string;
  title?: string;
  count?: number;
  hide_within?: number;
  past_minutes?: number;
  fast_while_visible?: boolean;
  refresh_button?: boolean;
  compact?: boolean;
}

/** One departure, as the route sensor and the get_departures action give it. */
export interface Departure {
  scheduled_departure: string;
  expected_departure: string;
  scheduled_arrival: string;
  expected_arrival: string;
  delay: number | null;
  arrival_delay: number | null;
  train: string;
  line: string;
  color: string | null;
  text_color?: string | null;
  headsign: string;
  platform: string | null;
  platform_changed?: boolean;
  usual_platform?: string | null;
  cancelled: boolean;
  realtime: boolean;
  trip_id: string;
  service_date?: string;
}

/** One stop of a train, as the get_train action gives it. */
export interface TrainStop {
  name: string;
  scheduled_arrival: string | null;
  scheduled_departure: string | null;
  expected_arrival: string | null;
  expected_departure: string | null;
  delay: number | null;
  platform: string | null;
  skipped: boolean;
}

/** The get_train action's response. */
export interface TrainResponse {
  departure: Departure;
  board: number;
  alight: number;
  stops: TrainStop[];
  person: string | null;
  following: "train" | "route" | null;
}

declare global {
  interface Window {
    customCards?: Array<Record<string, unknown>>;
    loadCardHelpers?: () => Promise<{
      createCardElement(config: Record<string, unknown>): HTMLElement;
    }>;
  }
}
