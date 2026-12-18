import { LitElement, css, html, nothing, type PropertyValues, type TemplateResult } from "lit";
import { property, state } from "lit/decorators.js";

import { defineElement } from "./define";
import { loadDashboardElements } from "./elements";
import { translator } from "./i18n";
import { age, gtfsColor, isLive, selectRows, type Row } from "./model";
import { BELL, BELL_OUTLINE, badge, openTrainDialog } from "./train-dialog";
import {
  cssColor,
  findTravel,
  personOf,
  routeColor,
  routeItems,
  travelIndex,
  type Travel,
} from "./routes";
import type { CardConfig, Departure, HassEntity, HomeAssistant, RouteItem } from "./types";

export const CARD_TYPE = "gtfs-commute-card";
const DOMAIN = "gtfs_commute";

// While the card is visible it asks for fast refresh this long, again and
// again (the action only lengthens a longer fast refresh, never shortens it).
const VISIBLE_FAST_MINUTES = 30;
const VISIBLE_FAST_EVERY = 5 * 60 * 1000;
// The departures are fetched again at least this often.
const FETCH_EVERY = 60 * 1000;
// Departures searched ahead (minutes), as the route sensor does.
const LOOKAHEAD = 1440;
// Departures fetched back at least this far (minutes).
const KEEP_DEPARTED_MINUTES = 60;
// Trains that left this recently are always listed (grey).
const RECENT_DEPARTED_MINUTES = 15;
// After turning off a follow on the card, its travel change is awaited this long.
const HOLD_AFTER_UNFOLLOW = 30 * 1000;
// The route's average delay is shown in the header from this many minutes.
const MIN_AVERAGE_DELAY = 5;
// Earlier trains reach back, and later ones ahead, at most this far (minutes).
const MAX_PAST = 1440;
const MAX_AHEAD = 1440;

export const DEFAULTS = {
  count: 5,
  hide_within: 0,
  past_minutes: 60,
  fast_while_visible: true,
  refresh_button: true,
  compact: false,
  follow_location: true,
  highlight_color: "primary",
  train_color: "blue",
};

type Config = CardConfig & typeof DEFAULTS;

class GtfsCommuteCard extends LitElement {
  @property({ attribute: false }) public hass?: HomeAssistant;

  @state() private _config?: Config;

  @state() private _now = Date.now();

  @state() private _fetched?: Departure[];

  /** How many "Earlier trains" windows are shown (header taps). */
  @state() private _pastSteps = 0;

  /** Extra trains shown below (More taps). */
  @state() private _extra = 0;

  /** The route shown (index in the card's routes). */
  @state() private _index = 0;

  /** The route was chosen by hand (until the travel state changes). */
  @state() private _manual = false;

  @state() private _menuOpen = false;

  private _travel?: Travel;
  private _travelSignature = "";
  // A follow was turned off on the card until then: the change of the travel
  // state that this causes does not move the card to another route.
  private _holdUntil = 0;

  /** Trains shown as still to leave since the card was opened. */
  private _seen = new Set<string>();
  private _clock?: number;
  private _fetching = false;
  private _fetchedFor = "";
  private _lastFetch = 0;
  private _visible = false;
  private _intersecting = false;
  private _observer?: IntersectionObserver;
  private _fastTimer?: number;

  public static async getConfigElement(): Promise<HTMLElement> {
    await import("./gtfs-commute-card-editor");
    return document.createElement(`${CARD_TYPE}-editor`);
  }

  public static getStubConfig(hass: HomeAssistant): CardConfig {
    const entity = Object.values(hass.entities).find(
      (entry) => entry?.platform === DOMAIN && entry.translation_key === "next_departure",
    );
    return {
      type: `custom:${CARD_TYPE}`,
      routes: entity ? [{ entity: entity.entity_id }] : [],
    };
  }

  public setConfig(config: CardConfig): void {
    if (!config) throw new Error("Invalid configuration");
    this._config = { ...DEFAULTS, ...config };
    this._fetchedFor = "";
    this._travelSignature = "";
    if (this._index >= this._items().length) this._show(0);
  }

  private _items(): RouteItem[] {
    return this._config ? routeItems(this._config) : [];
  }

  private _entity(): string | undefined {
    return this._items()[this._index]?.entity;
  }

  /** Show another route; the list starts again from its default. */
  private _show(index: number): void {
    if (index === this._index) return;
    this._index = index;
    this._fetched = undefined;
    this._fetchedFor = "";
    this._seen.clear();
    this._extra = 0;
    this._pastSteps = 0;
    if (this._visible && this._config?.fast_while_visible) this._keepFast();
  }

  /** Follow the person's travel state, unless a route was chosen by hand. */
  private _followTravel(): void {
    if (!this.hass || !this._config) return;
    const items = this._items();
    if (!this._config.follow_location || items.length === 0) {
      this._travel = undefined;
      return;
    }
    const travel = findTravel(this.hass, personOf(this.hass, this._config));
    this._travel = travel;
    const signature = travel ? `${travel.state}|${travel.origin}|${travel.destination}` : "";
    if (signature === this._travelSignature) return;
    this._travelSignature = signature;
    if (Date.now() < this._holdUntil) {
      // The follow turned off here: stay, as if chosen by hand.
      this._holdUntil = 0;
      this._manual = travelIndex(this.hass, items, travel) !== this._index;
      return;
    }
    this._manual = false;
    const index = travelIndex(this.hass, items, travel);
    this._show(index >= 0 ? index : 0);
  }

  public getCardSize(): number {
    if (!this._config || this._config.compact) return 1;
    return this._config.count + 2;
  }

  public override connectedCallback(): void {
    super.connectedCallback();
    void loadDashboardElements();
    this._clock = window.setInterval(() => {
      this._now = Date.now();
    }, 10000);
    this._observer = new IntersectionObserver((entries) => {
      for (const entry of entries) this._intersecting = entry.isIntersecting;
      this._setVisible(this._intersecting);
    });
    this._observer.observe(this);
    document.addEventListener("visibilitychange", this._onPageVisibility);
  }

  public override disconnectedCallback(): void {
    super.disconnectedCallback();
    window.clearInterval(this._clock);
    this._observer?.disconnect();
    this._observer = undefined;
    document.removeEventListener("visibilitychange", this._onPageVisibility);
    this._setVisible(false);
    this._seen.clear();
  }

  private _onPageVisibility = (): void => {
    this._setVisible(this._intersecting);
  };

  private _setVisible(visible: boolean): void {
    visible = visible && document.visibilityState === "visible";
    if (visible === this._visible) return;
    this._visible = visible;
    window.clearInterval(this._fastTimer);
    this._fastTimer = undefined;
    if (!visible) return;
    if (this._config?.fast_while_visible) {
      this._keepFast();
      this._fastTimer = window.setInterval(() => this._keepFast(), VISIBLE_FAST_EVERY);
    }
  }

  private _keepFast(): void {
    const entity = this._entity();
    if (!this.hass || !entity) return;
    if (!this._route()) return;
    void this.hass
      .callService(DOMAIN, "fast_refresh", {
        entity_id: entity,
        duration: VISIBLE_FAST_MINUTES,
        extend: true,
      })
      .catch(() => undefined);
  }

  private _route(): HassEntity | undefined {
    const entity = this._entity();
    const stateObj = entity ? this.hass?.states[entity] : undefined;
    return stateObj && Array.isArray(stateObj.attributes.departures) ? stateObj : undefined;
  }

  protected override willUpdate(changed: PropertyValues): void {
    if (changed.has("hass") || changed.has("_config")) this._followTravel();
    if (
      changed.has("hass") ||
      changed.has("_config") ||
      changed.has("_now") ||
      changed.has("_pastSteps") ||
      changed.has("_index")
    ) {
      this._maybeFetch();
    }
  }

  /** Fetch every departure of the day when the route sensor changed. */
  private _maybeFetch(): void {
    const route = this._route();
    if (!route || !this.hass || !this._config || this._fetching) return;
    // Always a little back, so a train seen leaving can stay on the card.
    const before = Math.max(this._pastMinutes(), KEEP_DEPARTED_MINUTES);
    const signature = `${route.entity_id}|${route.last_updated}|${before}`;
    if (signature === this._fetchedFor && Date.now() - this._lastFetch < FETCH_EVERY) return;
    this._fetching = true;
    this._fetchedFor = signature;
    this._lastFetch = Date.now();
    this.hass
      .callWS<{ response: { departures: Departure[] } }>({
        type: "call_service",
        domain: DOMAIN,
        service: "get_departures",
        service_data: { entity_id: route.entity_id, before, after: LOOKAHEAD },
        return_response: true,
      })
      .then((result) => {
        this._fetched = result.response.departures;
      })
      .catch(() => {
        this._fetched = undefined;
      })
      .finally(() => {
        this._fetching = false;
      });
  }

  private _title(route: HassEntity): string {
    return this._titleOf(this._items()[this._index], route);
  }

  private _titleOf(item: RouteItem | undefined, route: HassEntity): string {
    if (item?.title) return item.title;
    const entry = this.hass?.entities[route.entity_id];
    const device = entry?.device_id ? this.hass?.devices[entry.device_id] : undefined;
    return (
      device?.name_by_user ||
      device?.name ||
      String(route.attributes.origin ?? route.attributes.friendly_name ?? "")
    );
  }

  private _formatTime(value: Date): string {
    const locale = this.hass?.locale;
    const options: Intl.DateTimeFormatOptions = {
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: locale?.time_format === "12" ? "h12" : "h23",
    };
    if (locale?.time_zone === "server" && this.hass?.config.time_zone) {
      options.timeZone = this.hass.config.time_zone;
    }
    try {
      return value.toLocaleTimeString(locale?.language ?? "en", options);
    } catch {
      return value.toTimeString().slice(0, 5);
    }
  }

  /** Bell of the station follow (live notifications of the route's next trains). */
  private _renderStationFollow(route: HassEntity): TemplateResult | typeof nothing {
    if (!this.hass || !this._config) return nothing;
    const t = translator(this.hass);
    const person = personOf(this.hass, this._config);
    const following =
      findTravel(this.hass, person)?.followedRoute ===
      `${String(route.attributes.origin ?? "")}|${String(route.attributes.destination ?? "")}`;
    const toggle = (): void => this._toggleStationFollow(route.entity_id, person, following);
    // The same HA button both ways (same size): filled neutral while on, plain while off.
    return html`<ha-button
      class="station-follow"
      appearance=${following ? "filled" : "plain"}
      variant="neutral"
      size="s"
      title=${following ? t("stop_station_follow") : t("station_follow")}
      aria-label=${following ? t("stop_station_follow") : t("station_follow")}
      @click=${toggle}
      ><ha-svg-icon .path=${following ? BELL : BELL_OUTLINE}></ha-svg-icon
    ></ha-button>`;
  }

  private _toggleStationFollow(entity: string, person: string | undefined, following: boolean): void {
    if (!this.hass) return;
    const data: Record<string, unknown> = { entity_id: entity };
    if (person) data.person = person;
    if (following) {
      data.duration = 0;
      this._holdUntil = Date.now() + HOLD_AFTER_UNFOLLOW;
    }
    void this.hass.callService(DOMAIN, "follow_route", data);
  }

  private _startFast(): void {
    const entity = this._entity();
    if (!this.hass || !entity) return;
    void this.hass.callService(DOMAIN, "fast_refresh", { entity_id: entity });
  }

  /**
   * Realtime data is live while it is not older than the feed's normal
   * refresh interval; otherwise the card shows it without live colours.
   */
  private _isLive(attributes: Record<string, unknown>): boolean {
    return isLive(attributes, this._now);
  }

  private _pastMinutes(): number {
    if (!this._config) return 0;
    return Math.min(MAX_PAST, this._pastSteps * this._config.past_minutes);
  }

  private _headingKey = (event: KeyboardEvent): void => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      this._toggleMenu();
    }
  };

  private _avatarClick = (event: Event): void => {
    // The avatar switches to the next route; the rest of the header opens the list.
    event.stopPropagation();
    this._nextRoute();
  };

  private _avatarKey = (event: KeyboardEvent): void => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      this._nextRoute();
    }
  };

  private _nextRoute(): void {
    const count = this._items().length;
    if (count < 2) return;
    this._chooseRoute((this._index + 1) % count);
  }

  /** Show a route chosen by hand; the location's own route is no override. */
  private _chooseRoute(index: number): void {
    const located = this.hass ? travelIndex(this.hass, this._items(), this._travel) : -1;
    const automatic = located >= 0 ? located : 0;
    this._manual = index !== automatic;
    this._show(index);
  }

  private _toggleMenu(): void {
    if (this._items().length < 2) return;
    this._menuOpen = !this._menuOpen;
  }

  private _choose(index: number): void {
    this._menuOpen = false;
    this._chooseRoute(index);
  }

  private _earlier = (): void => {
    if (this._config && this._config.past_minutes > 0 && this._pastMinutes() < MAX_PAST) {
      this._pastSteps += 1;
    }
  };

  private _more = (): void => {
    if (this._config) this._extra += this._config.count;
  };

  private _less = (): void => {
    this._pastSteps = 0;
    this._extra = 0;
    if (this._manual) {
      this._manual = false;
      const index = this.hass ? travelIndex(this.hass, this._items(), this._travel) : -1;
      this._show(index >= 0 ? index : 0);
    }
  };

  private _openTrain(departure: Departure): void {
    const entity = this._entity();
    if (!this.hass || !this._config || !entity || !departure.service_date) return;
    openTrainDialog({
      hass: this.hass,
      entity,
      departure,
      person: personOf(this.hass, this._config),
      trainColor: cssColor(this._config.train_color),
    });
  }

  private _moreInfo(): void {
    this.dispatchEvent(
      new CustomEvent("hass-more-info", {
        detail: { entityId: this._entity() },
        bubbles: true,
        composed: true,
      }),
    );
  }

  protected override render(): TemplateResult | typeof nothing {
    if (!this._config || !this.hass) return nothing;
    const t = translator(this.hass);
    const entity = this._entity();
    if (!entity) return this._message(t("no_entity"));
    const route = this._route();
    if (!route) return this._message(t("not_a_route", { entity }));

    const attributes = route.attributes;
    const departures = this._fetched ?? (attributes.departures as Departure[]);
    const compact = this._config.compact;
    const onBoard = this._onBoardKey(route);
    const keep = new Set(this._seen);
    if (onBoard) keep.add(onBoard);
    const followed = this.hass
      ? findTravel(this.hass, personOf(this.hass, this._config))?.followedTrain
      : undefined;
    if (followed) keep.add(followed);
    const selection = selectRows(
      departures,
      this._now,
      compact ? 1 : this._config.count + this._extra,
      this._config.hide_within,
      compact ? 0 : this._pastMinutes(),
      compact ? undefined : keep,
      compact ? 0 : RECENT_DEPARTED_MINUTES,
    );
    for (const row of selection.upcoming) this._seen.add(row.key);
    const problem = attributes.problem as string | undefined;
    const problemText =
      problem && problem !== "timetable_pending"
        ? t(`problem_${problem}` as Parameters<typeof t>[0], {
            origin: String(attributes.origin ?? ""),
            destination: String(attributes.destination ?? ""),
          })
        : problem
          ? t("problem_timetable_pending")
          : undefined;

    if (compact) {
      return this._renderCompact(
        route,
        selection.upcoming[0],
        selection.following,
        problemText,
        !this._isLive(attributes),
      );
    }

    const stale = !this._isLive(attributes);
    const fastUntil = attributes.fast_refresh_until as string | null | undefined;
    const fast = !!fastUntil && new Date(fastUntil).getTime() > this._now;
    const updated = age(attributes.realtime_updated as string | null, this._now);
    const updatedText = !updated
      ? t("waiting")
      : stale
        ? t(`not_updated_${updated.unit}`, { n: updated.n })
        : t(`updated_${updated.unit}`, { n: updated.n });
    // Later trains while there are more within a day.
    const laterShown =
      !!selection.following && selection.following.time.getTime() - this._now <= MAX_AHEAD * 60000;
    const average = attributes.average_delay as number | null | undefined;
    // Only a notable average delay is shown.
    const averageDelay = typeof average === "number" && average >= MIN_AVERAGE_DELAY ? average : 0;
    const rows = [...selection.past, ...selection.upcoming];
    const items = this._items();
    const color = routeColor(items, this._index);
    const highlight = cssColor(this._config.highlight_color);
    const changed = this._pastSteps > 0 || this._extra > 0 || this._manual;

    return html`
      <ha-card class=${stale ? "not-live" : ""} style="--gtfs-commute-highlight:${highlight}">
        <div class="header">
          <div
            class="heading ${items.length > 1 ? "switchable" : ""}"
            role="button"
            tabindex="0"
            aria-label=${this._title(route)}
            aria-haspopup=${items.length > 1 ? "menu" : "false"}
            aria-expanded=${this._menuOpen ? "true" : "false"}
            @click=${() => this._toggleMenu()}
            @keydown=${this._headingKey}
          >
            <div
              class="avatar ${items.length > 1 ? "next" : ""}"
              style=${color ? `--gtfs-commute-route:${color}` : ""}
              role=${items.length > 1 ? "button" : "img"}
              tabindex=${items.length > 1 ? "0" : "-1"}
              aria-label=${t("next_route")}
              @click=${this._avatarClick}
              @keydown=${this._avatarKey}
            >
              <ha-icon icon="mdi:train"></ha-icon>
            </div>
            <div class="heading-text ${items.length > 1 ? "switchable" : ""}">
              ${items.length > 1 ? html`<ha-ripple></ha-ripple>` : nothing}
              <div class="title">
                ${this._title(route)}${items.length > 1
                  ? html`<ha-icon
                      class="chevron"
                      icon=${this._menuOpen ? "mdi:menu-up" : "mdi:menu-down"}
                    ></ha-icon>`
                  : nothing}
              </div>
              ${stale
                ? html`<div class="subtitle stale">${updatedText}</div>`
                : averageDelay
                  ? html`<div class="subtitle">${t("average_delay", { n: averageDelay })}</div>`
                  : nothing}
            </div>
          </div>
          ${fast
            ? html`<div class="live" role="img" aria-label=${t("fast_on")}>
                <span class="pulse"></span>
              </div>`
            : this._config.refresh_button
              ? html`<ha-icon-button class="refresh" .label=${t("fast_off")} @click=${this._startFast}>
                  ${stale ? html`<span class="alert">!</span>` : html`<ha-icon icon="mdi:refresh"></ha-icon>`}
                </ha-icon-button>`
              : nothing}
          ${this._renderStationFollow(route)}
        </div>
        ${this._menuOpen ? this._renderMenu(items) : nothing}
        ${problemText ? html`<div class="problem">${problemText}</div>` : nothing}
        ${rows.map((row) =>
          this._renderRow(row, row.key === onBoard ? route : undefined, row.key === followed),
        )}
        ${!problemText && !selection.upcoming.length
          ? html`<div class="empty">${t("no_trains")}</div>`
          : nothing}
        <div class="footer">
          <div class="footer-start">
            ${laterShown
              ? html`<ha-button appearance="plain" @click=${this._more}>${t("more")}</ha-button>`
              : nothing}
          </div>
          ${changed
            ? html`<ha-icon-button class="reset" .label=${t("less")} @click=${this._less}>
                <ha-icon icon="mdi:restore"></ha-icon>
              </ha-icon-button>`
            : html`<span></span>`}
          <div class="footer-end">
            ${this._config.past_minutes > 0 && this._pastMinutes() < MAX_PAST
              ? html`<ha-button appearance="plain" @click=${this._earlier}>${t("earlier")}</ha-button>`
              : nothing}
          </div>
        </div>
      </ha-card>
    `;
  }

  /** Key of the train the person is on, when it is a train of ``route``. */
  private _onBoardKey(route: HassEntity): string | undefined {
    const travel = this._travel;
    if (travel?.state !== "on_train" || !travel.trainKey) return undefined;
    const attributes = route.attributes;
    if (attributes.origin !== travel.origin || attributes.destination !== travel.destination) {
      return undefined;
    }
    return travel.trainKey;
  }

  private _renderMenu(items: RouteItem[]): TemplateResult {
    return html`
      <div class="scrim" @click=${() => (this._menuOpen = false)}></div>
      <div class="menu" role="menu">
        ${items.map((item, index) => {
          const stateObj = this.hass?.states[item.entity];
          const color = routeColor(items, index);
          return html`<div
            class="menu-item ${index === this._index ? "selected" : ""}"
            role="menuitemradio"
            aria-checked=${index === this._index ? "true" : "false"}
            tabindex="0"
            @click=${() => this._choose(index)}
            @keydown=${(event: KeyboardEvent) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                this._choose(index);
              } else if (event.key === "Escape") {
                this._menuOpen = false;
              }
            }}
          >
            <ha-ripple></ha-ripple>
            <div class="avatar small" style=${color ? `--gtfs-commute-route:${color}` : ""}>
              <ha-icon icon="mdi:train"></ha-icon>
            </div>
            <div class="menu-text">
              <div class="title">${stateObj ? this._titleOf(item, stateObj) : item.entity}</div>
            </div>
          </div>`;
        })}
      </div>
    `;
  }

  private _message(text: string): TemplateResult {
    return html`<ha-card><div class="problem">${text}</div></ha-card>`;
  }

  private _badge(row: Row): TemplateResult {
    const departure = row.departure;
    const background = row.departed
      ? "var(--disabled-text-color)"
      : (gtfsColor(departure.color) ?? "var(--primary-color)");
    const color = gtfsColor(departure.text_color) ?? "#ffffff";
    return html`<span class="line" style="background:${background};color:${color}"
      >${badge(departure)}</span
    >`;
  }

  private _platform(row: Row): TemplateResult {
    const t = translator(this.hass);
    const departure = row.departure;
    if (departure.cancelled) return html`<span class="cancelled">${t("cancelled")}</span>`;
    // Without a platform from the provider: the usual one, in plain colours.
    const shown = departure.platform ?? departure.usual_platform ?? null;
    const kind = !shown
      ? "none"
      : row.departed
        ? "departed"
        : !departure.platform
          ? "usual"
          : departure.platform_changed
            ? "changed"
            : "realtime";
    return html`<span class="platform ${kind}">${shown ?? ""}</span>`;
  }

  private _timeClass(row: Row): string {
    const departure = row.departure;
    if (row.departed) return "departed";
    if (departure.cancelled) return "late struck";
    if (row.late) return "late";
    return departure.realtime ? "on-time" : "";
  }

  /** Expected time; when late, "+N" and the struck timetable time below it. */
  private _renderTime(row: Row): TemplateResult {
    const delay = Math.round(row.departure.delay ?? 0);
    return html`<div class="time ${this._timeClass(row)}">${this._formatTime(row.time)}</div>
      ${row.late
        ? html`<div class="sub-time">
            ${delay > 0 ? html`<span class="delay">+${delay}</span>` : nothing}
            <span class="scheduled">${this._formatTime(row.scheduled)}</span>
          </div>`
        : nothing}`;
  }

  private _renderRow(row: Row, onBoardRoute?: HassEntity, followed = false): TemplateResult {
    const t = translator(this.hass);
    const departure = row.departure;
    const notes: string[] = [];
    if (onBoardRoute) {
      // The person's own train: not grey, with where they get off.
      row = { ...row, departed: false };
      notes.push(
        t("on_board", {
          destination: String(onBoardRoute.attributes.destination ?? ""),
          time: this._formatTime(new Date(departure.expected_arrival)),
        }),
      );
    } else if (followed && !row.departed) {
      notes.push(t("following"));
    }
    if (departure.platform_changed && !departure.cancelled && !row.departed) {
      notes.push(t("platform_changed"));
    }
    return html`
      <div
        class="row clickable ${row.departed ? "is-departed" : ""} ${onBoardRoute || followed
          ? "on-board"
          : ""}"
        role="button"
        tabindex="0"
        @click=${() => this._openTrain(departure)}
        @keydown=${(event: KeyboardEvent) => {
          if (event.key === "Enter" || event.key === " ") this._openTrain(departure);
        }}
      >
        <div>${this._renderTime(row)}</div>
        ${this._badge(row)}
        <div class="text">
          <div class="headsign">${departure.headsign}</div>
          ${notes.length ? html`<div class="note">${notes.join(" · ")}</div>` : nothing}
        </div>
        ${this._platform(row)}
      </div>
    `;
  }

  private _renderCompact(
    route: HassEntity,
    row: Row | undefined,
    following: Row | undefined,
    problemText: string | undefined,
    stale: boolean,
  ): TemplateResult {
    const t = translator(this.hass);
    if (!row) {
      return html`<ha-card class="compact-card">
        <div class="problem">${problemText ?? t("no_trains")}</div>
      </ha-card>`;
    }
    const departure = row.departure;
    const notes: string[] = [];
    if (following) notes.push(t("then", { time: this._formatTime(following.time) }));
    notes.push(t("towards", { headsign: String(route.attributes.destination ?? "") }));
    return html`
      <ha-card class="compact-card ${stale ? "not-live" : ""}" @click=${this._moreInfo}>
        <div class="row compact">
          <div>${this._renderTime(row)}</div>
          ${this._badge(row)}
          <div class="text">
            <div class="headsign title">${departure.headsign}</div>
            <div class="note">${notes.join(" · ")}</div>
          </div>
          ${this._platform(row)}
        </div>
      </ha-card>
    `;
  }

  static override styles = css`
    :host {
      display: block;
    }
    ha-card {
      position: relative;
      overflow: hidden;
      --gtfs-commute-divider: color-mix(in srgb, var(--divider-color) 45%, transparent);
    }
    .header {
      display: flex;
      align-items: center;
      gap: 4px;
      padding: 8px 8px 8px 8px;
    }
    .heading {
      position: relative;
      user-select: none;
      -webkit-user-select: none;
      -webkit-touch-callout: none;
      flex: 1;
      min-width: 0;
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 4px 8px;
      border-radius: 12px;
      cursor: pointer;
      outline: none;
    }
    .heading:focus-visible {
      outline: 2px solid var(--primary-color);
    }
    .avatar ha-icon {
      --mdc-icon-size: 20px;
    }
    .avatar {
      width: 36px;
      height: 36px;
      border-radius: 18px;
      flex: none;
      display: flex;
      align-items: center;
      justify-content: center;
      --gtfs-commute-route: var(--primary-color);
      background: color-mix(in srgb, var(--gtfs-commute-route) 20%, transparent);
      color: var(--gtfs-commute-route);
    }
    .avatar.next {
      cursor: pointer;
      outline: none;
    }
    .avatar.next:focus-visible {
      outline: 2px solid var(--primary-color);
    }
    .chevron {
      --mdc-icon-size: 20px;
      color: var(--secondary-text-color);
      vertical-align: middle;
      margin-left: 2px;
    }
    .avatar.small {
      width: 32px;
      height: 32px;
    }
    .heading-text {
      position: relative;
      min-width: 0;
      padding: 4px 8px;
      margin: -4px -8px;
      border-radius: 8px;
    }
    .heading-text.switchable {
      --ha-ripple-color: var(--primary-text-color);
    }
    .title {
      font-size: 14px;
      font-weight: 500;
      line-height: 20px;
      color: var(--primary-text-color);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .subtitle {
      font-size: 12px;
      line-height: 16px;
      color: var(--secondary-text-color);
    }
    .subtitle.stale {
      color: var(--error-color);
    }
    .refresh,
    .reset,
    .station-follow {
      flex: none;
      color: var(--secondary-text-color);
    }
    .live {
      flex: none;
      width: 48px;
      height: 48px;
      display: flex;
      align-items: center;
      justify-content: center;
      color: var(--success-color);
    }
    .pulse {
      position: relative;
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: currentColor;
    }
    .pulse::after {
      content: "";
      position: absolute;
      inset: 0;
      border-radius: 50%;
      background: currentColor;
      animation: pulse 2s ease-out infinite;
    }
    @keyframes pulse {
      from {
        transform: scale(1);
        opacity: 0.5;
      }
      to {
        transform: scale(2.6);
        opacity: 0;
      }
    }
    @media (prefers-reduced-motion: reduce) {
      .pulse::after {
        animation: none;
      }
    }
    .alert {
      width: 24px;
      height: 24px;
      border-radius: 12px;
      background: var(--error-color);
      color: #ffffff;
      font-size: 16px;
      font-weight: 700;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .row.clickable {
      cursor: pointer;
    }
    .row.clickable:hover {
      background: rgba(127, 127, 127, 0.06);
    }
    .row {
      display: grid;
      /* The time column is as wide in every row, so the badges line up. */
      grid-template-columns: minmax(4.6em, auto) auto minmax(0, 1fr) auto;
      column-gap: 12px;
      align-items: center;
      padding: 8px 16px;
      min-height: 44px;
      box-sizing: border-box;
      border-top: 1px solid var(--gtfs-commute-divider);
    }
    .row.compact {
      border-top: none;
      padding: 12px 16px;
    }
    .compact-card {
      cursor: pointer;
    }
    .time {
      font-size: 14px;
      font-weight: 700;
      line-height: 20px;
      font-variant-numeric: tabular-nums;
      color: var(--primary-text-color);
    }
    .compact .time {
      font-size: 16px;
      line-height: 20px;
    }
    .time.on-time {
      color: var(--success-color);
    }
    .time.late {
      color: var(--error-color);
    }
    .time.struck {
      text-decoration: line-through;
    }
    .time.departed {
      color: var(--disabled-text-color);
    }
    .sub-time {
      display: flex;
      gap: 4px;
      font-size: 12px;
      line-height: 16px;
      white-space: nowrap;
    }
    .delay {
      font-weight: 700;
      color: var(--error-color);
      font-variant-numeric: tabular-nums;
    }
    .not-live .delay {
      color: var(--primary-text-color);
    }
    .is-departed .delay {
      color: var(--disabled-text-color);
    }
    .scheduled {
      color: var(--secondary-text-color);
      text-decoration: line-through;
      font-variant-numeric: tabular-nums;
    }
    .line {
      min-width: 24px;
      height: 24px;
      box-sizing: border-box;
      padding: 0 7px;
      border-radius: 4px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-size: 13px;
      line-height: 16px;
      font-weight: 700;
    }
    .line .number {
      margin-left: 4px;
      font-weight: 400;
    }
    .text {
      min-width: 0;
    }
    .headsign {
      font-size: 14px;
      font-weight: 500;
      line-height: 20px;
      color: var(--primary-text-color);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .headsign.title {
      font-size: 14px;
      font-weight: 500;
    }
    .note {
      font-size: 12px;
      line-height: 16px;
      color: var(--secondary-text-color);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .is-departed .headsign,
    .is-departed .note,
    .is-departed .scheduled {
      color: var(--disabled-text-color);
    }
    .platform {
      width: 24px;
      height: 24px;
      box-sizing: border-box;
      border: 1.5px solid var(--primary-text-color);
      border-radius: 4px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 13px;
      font-weight: 500;
      color: var(--primary-text-color);
      font-variant-numeric: tabular-nums;
    }
    .platform.none {
      border-color: transparent;
    }
    .platform.realtime {
      border-color: var(--success-color);
      color: var(--success-color);
    }
    .platform.changed {
      border-color: var(--warning-color);
      color: var(--warning-color);
      background: rgba(var(--rgb-warning-color, 255, 166, 0), 0.12);
    }
    .platform.departed {
      border-color: var(--disabled-text-color);
      color: var(--disabled-text-color);
    }
    .cancelled {
      height: 24px;
      box-sizing: border-box;
      padding: 0 8px;
      border-radius: 4px;
      display: inline-flex;
      align-items: center;
      background: var(--error-color);
      color: #ffffff;
      font-size: 12px;
      font-weight: 500;
    }
    /* Not live: no realtime colours. */
    .not-live .time.on-time,
    .not-live .time.late,
    .not-live .platform.realtime,
    .not-live .platform.changed {
      color: var(--primary-text-color);
      border-color: var(--primary-text-color);
      background: none;
    }
    .not-live .cancelled {
      background: none;
      color: var(--primary-text-color);
      border: 1.5px solid var(--primary-text-color);
    }
    .problem,
    .empty {
      padding: 12px 16px;
      font-size: 14px;
      line-height: 20px;
      color: var(--primary-text-color);
    }
    .problem {
      margin: 0 16px 12px;
      border-radius: 8px;
      background: rgba(var(--rgb-warning-color, 255, 166, 0), 0.12);
    }
    ha-card > .problem:first-child {
      margin-top: 12px;
    }
    .footer {
      display: grid;
      grid-template-columns: 1fr auto 1fr;
      align-items: center;
      padding: 4px 8px;
      min-height: 48px;
      box-sizing: border-box;
      border-top: 1px solid var(--gtfs-commute-divider);
    }
    .footer-start {
      justify-self: start;
    }
    .footer-end {
      justify-self: end;
    }
    .reset {
      color: var(--primary-color);
    }
    /* The person's own train. */
    .row.on-board {
      background: color-mix(in srgb, var(--gtfs-commute-highlight) 12%, transparent);
      box-shadow: inset 3px 0 0 var(--gtfs-commute-highlight);
    }
    .row.on-board .note {
      color: var(--primary-text-color);
      white-space: normal;
    }
    /* Route menu (hold the header). */
    .scrim {
      position: fixed;
      inset: 0;
      z-index: 1;
    }
    .menu {
      position: absolute;
      top: 56px;
      left: 8px;
      right: 8px;
      z-index: 2;
      padding: 4px 0;
      border-radius: 12px;
      background: var(--card-background-color, var(--ha-card-background, #fff));
      box-shadow: var(--ha-card-box-shadow, 0 4px 16px rgba(0, 0, 0, 0.25));
      border: 1px solid var(--gtfs-commute-divider);
    }
    .menu-item {
      position: relative;
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 8px 16px;
      cursor: pointer;
      outline: none;
    }
    .menu-item:focus-visible {
      outline: 2px solid var(--primary-color);
      outline-offset: -2px;
    }
    .menu-item.selected {
      background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.08);
    }
    .menu-text {
      min-width: 0;
    }
  `;
}

defineElement(CARD_TYPE, GtfsCommuteCard);
