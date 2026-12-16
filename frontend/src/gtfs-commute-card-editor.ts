import { LitElement, html, nothing } from "lit";
import { property, state } from "lit/decorators.js";

import { defineElement } from "./define";
import { loadEditorElements } from "./elements";
import { CARD_TYPE, DEFAULTS } from "./gtfs-commute-card";
import { translator, type TextKey } from "./i18n";
import type { CardConfig, HomeAssistant } from "./types";

interface SchemaItem {
  name: string;
  selector?: Record<string, unknown>;
  type?: string;
  schema?: SchemaItem[];
}

const SCHEMA: SchemaItem[] = [
  {
    name: "entity",
    selector: {
      entity: { filter: { integration: "gtfs_commute", domain: "sensor", device_class: "timestamp" } },
    },
  },
  { name: "title", selector: { text: {} } },
  {
    name: "",
    type: "grid",
    schema: [
      { name: "count", selector: { number: { min: 1, max: 20, mode: "box" } } },
      {
        name: "hide_within",
        selector: { number: { min: 0, max: 60, mode: "box", unit_of_measurement: "min" } },
      },
    ],
  },
  {
    name: "past_minutes",
    selector: { number: { min: 0, max: 720, mode: "box", unit_of_measurement: "min" } },
  },
  { name: "fast_while_visible", selector: { boolean: {} } },
  { name: "refresh_button", selector: { boolean: {} } },
  { name: "compact", selector: { boolean: {} } },
];

const HELPERS: Partial<Record<string, TextKey>> = {
  entity: "help_entity",
  title: "help_title",
  past_minutes: "help_past_minutes",
  fast_while_visible: "help_fast_while_visible",
  refresh_button: "help_refresh_button",
};

class GtfsCommuteCardEditor extends LitElement {
  @property({ attribute: false }) public hass?: HomeAssistant;

  @state() private _config?: CardConfig;

  @state() private _ready = false;

  public setConfig(config: CardConfig): void {
    this._config = config;
  }

  public override connectedCallback(): void {
    super.connectedCallback();
    void loadEditorElements().then(() => {
      this._ready = true;
    });
  }

  protected override render() {
    if (!this.hass || !this._config) return nothing;
    if (!this._ready) return html`<div class="loading">…</div>`;
    const t = translator(this.hass);
    return html`<ha-form
      .hass=${this.hass}
      .data=${{ ...DEFAULTS, ...this._config }}
      .schema=${SCHEMA}
      .computeLabel=${(item: SchemaItem) => (item.name ? t(item.name as TextKey) : "")}
      .computeHelper=${(item: SchemaItem) => {
        const key = HELPERS[item.name];
        return key ? t(key) : undefined;
      }}
      @value-changed=${this._changed}
    ></ha-form>`;
  }

  private _changed(event: CustomEvent<{ value: Record<string, unknown> }>): void {
    event.stopPropagation();
    const value = { ...event.detail.value };
    // Keep the YAML short: leave out what equals the default.
    for (const [key, fallback] of Object.entries(DEFAULTS)) {
      if (value[key] === fallback) delete value[key];
    }
    if (!value.title) delete value.title;
    this._config = { ...(value as unknown as CardConfig), type: this._config?.type ?? `custom:${CARD_TYPE}` };
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config: this._config },
        bubbles: true,
        composed: true,
      }),
    );
  }
}

defineElement(`${CARD_TYPE}-editor`, GtfsCommuteCardEditor);
