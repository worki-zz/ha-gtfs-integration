import { LitElement, css, html, nothing } from "lit";
import { property, state } from "lit/decorators.js";
import { live } from "lit/directives/live.js";

import { defineElement } from "./define";
import { loadEditorElements } from "./elements";
import { CARD_TYPE, DEFAULTS } from "./gtfs-commute-card";
import { translator, type TextKey } from "./i18n";
import { routeColor, routeItems } from "./routes";
import type { CardConfig, HomeAssistant, RouteItem } from "./types";

interface SchemaItem {
  name: string;
  selector?: Record<string, unknown>;
  type?: string;
  schema?: SchemaItem[];
}

const ROUTE_SELECTOR = {
  entity: { filter: { integration: "gtfs_commute", domain: "sensor", device_class: "timestamp" } },
};

const ROUTE_SCHEMA: SchemaItem[] = [
  { name: "title", selector: { text: {} } },
  { name: "color", selector: { ui_color: {} } },
];

const SCHEMA: SchemaItem[] = [
  { name: "follow_location", selector: { boolean: {} } },
  { name: "person", selector: { entity: { filter: { domain: "person" } } } },
  { name: "highlight_color", selector: { ui_color: { default_color: "primary" } } },
  { name: "train_color", selector: { ui_color: { default_color: "blue" } } },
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
  title: "help_title",
  follow_location: "help_follow_location",
  person: "help_person",
  highlight_color: "help_highlight_color",
  train_color: "help_train_color",
  past_minutes: "help_past_minutes",
  fast_while_visible: "help_fast_while_visible",
  refresh_button: "help_refresh_button",
};

class GtfsCommuteCardEditor extends LitElement {
  @property({ attribute: false }) public hass?: HomeAssistant;

  @state() private _config?: CardConfig;

  @state() private _ready = false;

  /** The route whose title and colour are open for editing. */
  @state() private _editing = -1;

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
    const routes = routeItems(this._config);
    const label = (item: SchemaItem) => (item.name ? t(item.name as TextKey) : "");
    const helper = (item: SchemaItem) => {
      const key = HELPERS[item.name];
      return key ? t(key) : undefined;
    };
    return html`
      <div class="section">
        <div class="heading">${t("routes")}</div>
        <div class="help">${t("help_routes")}</div>
        <ha-sortable handle-selector=".handle" @item-moved=${this._moved}>
          <div class="routes">
            ${routes.map(
              (item, index) =>
                html`<div class="item">
                  <div class="route">
                    <div class="handle"><ha-icon icon="mdi:drag"></ha-icon></div>
                    <span
                      class="dot"
                      style="background:${routeColor(routes, index) ?? "var(--primary-color)"}"
                    ></span>
                    <ha-selector
                      class="picker"
                      .hass=${this.hass}
                      .selector=${ROUTE_SELECTOR}
                      .value=${item.entity}
                      .required=${true}
                      @value-changed=${(event: CustomEvent<{ value?: string }>) =>
                        this._setRoute(index, { ...item, entity: event.detail.value ?? "" })}
                    ></ha-selector>
                    <ha-icon-button
                      .label=${t("edit_route")}
                      @click=${() => (this._editing = this._editing === index ? -1 : index)}
                    >
                      <ha-icon icon="mdi:pencil"></ha-icon>
                    </ha-icon-button>
                    <ha-icon-button .label=${t("remove_route")} @click=${() => this._remove(index)}>
                      <ha-icon icon="mdi:close"></ha-icon>
                    </ha-icon-button>
                  </div>
                  ${this._editing === index
                    ? html`<ha-form
                        class="route-form"
                        .hass=${this.hass}
                        .data=${item}
                        .schema=${ROUTE_SCHEMA}
                        .computeLabel=${label}
                        .computeHelper=${helper}
                        @value-changed=${(event: CustomEvent<{ value: RouteItem }>) => {
                          event.stopPropagation();
                          this._setRoute(index, { ...item, ...event.detail.value });
                        }}
                      ></ha-form>`
                    : nothing}
                </div>`,
            )}
          </div>
        </ha-sortable>
        <ha-selector
          class="add"
          .hass=${this.hass}
          .selector=${ROUTE_SELECTOR}
          .label=${t("add_route")}
          .required=${false}
          .value=${live("")}
          @value-changed=${this._add}
        ></ha-selector>
      </div>
      <ha-form
        .hass=${this.hass}
        .data=${{ ...DEFAULTS, ...this._config }}
        .schema=${SCHEMA}
        .computeLabel=${label}
        .computeHelper=${helper}
        @value-changed=${this._changed}
      ></ha-form>
    `;
  }

  private _routes(): RouteItem[] {
    return this._config ? routeItems(this._config).map((item) => ({ ...item })) : [];
  }

  private _setRoutes(routes: RouteItem[]): void {
    const config: CardConfig = { ...(this._config as CardConfig) };
    // One list of routes replaces the single route of older cards.
    delete config.entity;
    delete config.title;
    config.routes = routes.map((item) => {
      const clean: RouteItem = { entity: item.entity };
      if (item.title) clean.title = item.title;
      if (item.color) clean.color = item.color;
      return clean;
    });
    this._fire(config);
  }

  private _setRoute(index: number, item: RouteItem): void {
    const routes = this._routes();
    if (!item.entity) {
      this._remove(index);
      return;
    }
    routes[index] = item;
    this._setRoutes(routes);
  }

  private _remove(index: number): void {
    const routes = this._routes();
    routes.splice(index, 1);
    this._editing = -1;
    this._setRoutes(routes);
  }

  private _add = (event: CustomEvent<{ value?: string }>): void => {
    event.stopPropagation();
    const entity = event.detail.value;
    if (!entity) return;
    this._setRoutes([...this._routes(), { entity }]);
  };

  private _moved = (event: CustomEvent<{ oldIndex: number; newIndex: number }>): void => {
    event.stopPropagation();
    const routes = this._routes();
    const [moved] = routes.splice(event.detail.oldIndex, 1);
    routes.splice(event.detail.newIndex, 0, moved);
    this._editing = -1;
    this._setRoutes(routes);
  };

  private _changed(event: CustomEvent<{ value: Record<string, unknown> }>): void {
    event.stopPropagation();
    const value = { ...event.detail.value };
    // Keep the YAML short: leave out what equals the default.
    for (const [key, fallback] of Object.entries(DEFAULTS)) {
      if (value[key] === fallback) delete value[key];
    }
    if (!value.person) delete value.person;
    this._fire({ ...(value as unknown as CardConfig), type: this._config?.type ?? `custom:${CARD_TYPE}` });
  }

  private _fire(config: CardConfig): void {
    this._config = config;
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config },
        bubbles: true,
        composed: true,
      }),
    );
  }

  static override styles = css`
    .section {
      margin-bottom: 24px;
    }
    .heading {
      font-size: 16px;
      font-weight: 500;
      margin-bottom: 4px;
    }
    .help {
      font-size: 12px;
      color: var(--secondary-text-color);
      margin-bottom: 8px;
    }
    .route {
      display: flex;
      align-items: center;
      gap: 4px;
      margin-bottom: 8px;
    }
    .handle {
      cursor: move;
      padding-right: 4px;
      color: var(--secondary-text-color);
      display: flex;
    }
    .dot {
      width: 12px;
      height: 12px;
      border-radius: 6px;
      flex: none;
      margin-right: 4px;
    }
    .picker {
      flex: 1;
      min-width: 0;
    }
    .route-form {
      display: block;
      margin: 0 0 16px 40px;
    }
    .add {
      display: block;
    }
  `;
}

defineElement(`${CARD_TYPE}-editor`, GtfsCommuteCardEditor);
