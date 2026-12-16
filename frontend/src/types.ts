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
  callService(
    domain: string,
    service: string,
    data?: Record<string, unknown>,
  ): Promise<unknown>;
  callWS<T>(message: Record<string, unknown>): Promise<T>;
}

export interface CardConfig {
  type: string;
  entity?: string;
  title?: string;
  count?: number;
  hide_within?: number;
  past_minutes?: number;
  fast_while_visible?: boolean;
  refresh_button?: boolean;
  show_arrival?: boolean;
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
  cancelled: boolean;
  realtime: boolean;
  trip_id: string;
  service_date?: string;
}

declare global {
  interface Window {
    customCards?: Array<Record<string, unknown>>;
    loadCardHelpers?: () => Promise<{
      createCardElement(config: Record<string, unknown>): HTMLElement;
    }>;
  }
}
