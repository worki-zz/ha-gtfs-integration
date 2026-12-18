// The train details dialog: every stop of one train, and following it.
import { LitElement, css, html, nothing, type TemplateResult } from "lit";
import { property, state } from "lit/decorators.js";

import { defineElement } from "./define";
import { translator } from "./i18n";
import { badgeText, gtfsColor, isLive } from "./model";
import {
  arrivalDelay,
  headerDelay,
  trainItems,
  trainPosition,
  type Expanded,
  type Item,
  type StopItem,
} from "./train";
import type { Departure, HomeAssistant, TrainResponse } from "./types";

export const DIALOG_TAG = "gtfs-commute-train-dialog";
const DOMAIN = "gtfs_commute";
// The train is fetched again this often while the dialog is open.
const REFETCH_EVERY = 30 * 1000;

const CLOSE =
  "M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z";
const CHEVRON_UP = "M7.41,15.41L12,10.83L16.59,15.41L18,14L12,8L6,14L7.41,15.41Z";
const CHEVRON_DOWN = "M7.41,8.58L12,13.17L16.59,8.58L18,10L12,16L6,10L7.41,8.58Z";
const TRAIN =
  "M12,2C8,2 4,2.5 4,6V15.5A3.5,3.5 0 0,0 7.5,19L6,20.5V21H8.23L10.23,19H14L16,21H18V20.5L16.5,19A3.5,3.5 0 0,0 20,15.5V6C20,2.5 16.42,2 12,2M7.5,17A1.5,1.5 0 0,1 6,15.5A1.5,1.5 0 0,1 7.5,14A1.5,1.5 0 0,1 9,15.5A1.5,1.5 0 0,1 7.5,17M11,10H6V6H11V10M13,10V6H18V10H13M16.5,17A1.5,1.5 0 0,1 15,15.5A1.5,1.5 0 0,1 16.5,14A1.5,1.5 0 0,1 18,15.5A1.5,1.5 0 0,1 16.5,17Z";
export const BELL_OUTLINE =
  "M10 21H14C14 22.1 13.1 23 12 23S10 22.1 10 21M21 19V20H3V19L5 17V11C5 7.9 7 5.2 10 4.3V4C10 2.9 10.9 2 12 2S14 2.9 14 4V4.3C17 5.2 19 7.9 19 11V17L21 19M17 11C17 8.2 14.8 6 12 6S7 8.2 7 11V18H17V11Z";
// mdi:bell-badge (on)
export const BELL =
  "M21 6.5C21 8.43 19.43 10 17.5 10S14 8.43 14 6.5 15.57 3 17.5 3 21 4.57 21 6.5M19 11.79C18.5 11.92 18 12 17.5 12C14.47 12 12 9.53 12 6.5C12 5.03 12.58 3.7 13.5 2.71C13.15 2.28 12.61 2 12 2C10.9 2 10 2.9 10 4V4.29C7.03 5.17 5 7.9 5 11V17L3 19V20H21V19L19 17V11.79M12 23C13.11 23 14 22.11 14 21H10C10 22.11 10.9 23 12 23Z";

/** A line badge's content: the line, and a thin train number for lines without one. */
export function badge(departure: Departure): TemplateResult {
  const text = badgeText(departure);
  return text.number ? html`${text.line}<span class="number">${text.number}</span>` : html`${text.line}`;
}

export interface TrainDialogParams {
  hass: HomeAssistant;
  entity: string;
  departure: Departure;
  person?: string;
  /** CSS colour of the train and the travelled rail. */
  trainColor?: string;
}

function formatTime(hass: HomeAssistant, value: Date): string {
  const locale = hass.locale;
  const options: Intl.DateTimeFormatOptions = {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: locale?.time_format === "12" ? "h12" : "h23",
  };
  if (locale?.time_zone === "server" && hass.config.time_zone) {
    options.timeZone = hass.config.time_zone;
  }
  try {
    return value.toLocaleTimeString(locale?.language ?? "en", options);
  } catch {
    return value.toTimeString().slice(0, 5);
  }
}

function icon(path: string, size = 24): TemplateResult {
  return html`<svg width=${size} height=${size} viewBox="0 0 24 24" aria-hidden="true">
    <path d=${path}></path>
  </svg>`;
}

class GtfsCommuteTrainDialog extends LitElement {
  @property({ attribute: false }) public hass?: HomeAssistant;

  @state() private _params?: TrainDialogParams;

  @state() private _train?: TrainResponse;

  @state() private _error = false;

  @state() private _busy = false;

  @state() private _expanded: Expanded = { earlier: false, middle: false, more: false };

  @state() private _now = Date.now();

  private _timer?: number;

  public showDialog(params: TrainDialogParams): void {
    this._params = params;
    this.hass = params.hass;
    this._train = undefined;
    this._error = false;
    this._expanded = { earlier: false, middle: false, more: false };
    void this._fetch();
    window.clearInterval(this._timer);
    this._timer = window.setInterval(() => {
      this._now = Date.now();
      void this._fetch();
    }, REFETCH_EVERY);
    document.addEventListener("keydown", this._keydown);
  }

  public closeDialog(): void {
    window.clearInterval(this._timer);
    document.removeEventListener("keydown", this._keydown);
    this._params = undefined;
    this.remove();
  }

  override disconnectedCallback(): void {
    window.clearInterval(this._timer);
    document.removeEventListener("keydown", this._keydown);
    super.disconnectedCallback();
  }

  private _keydown = (event: KeyboardEvent): void => {
    if (event.key === "Escape") this.closeDialog();
  };

  private _data(): Record<string, unknown> {
    const params = this._params!;
    const data: Record<string, unknown> = {
      entity_id: params.entity,
      trip_id: params.departure.trip_id,
      service_date: params.departure.service_date,
    };
    if (params.person) data.person = params.person;
    return data;
  }

  private async _fetch(): Promise<void> {
    if (!this._params || !this.hass) return;
    try {
      const result = await this.hass.callWS<{ response: TrainResponse }>({
        type: "call_service",
        domain: DOMAIN,
        service: "get_train",
        service_data: this._data(),
        return_response: true,
      });
      this._train = result.response;
      this._error = false;
    } catch {
      this._error = true;
    }
    this._now = Date.now();
  }

  private async _follow(on: boolean): Promise<void> {
    if (!this.hass || !this._params || this._busy) return;
    this._busy = true;
    const data = this._data();
    if (!on) {
      delete data.trip_id;
      delete data.service_date;
      data.duration = 0;
    }
    try {
      await this.hass.callService(DOMAIN, "follow_route", data);
    } catch {
      this._error = true;
    }
    await this._fetch();
    this._busy = false;
  }

  protected override render(): TemplateResult | typeof nothing {
    if (!this._params || !this.hass) return nothing;
    const t = translator(this.hass);
    const departure = this._train?.departure ?? this._params.departure;
    const background = gtfsColor(departure.color) ?? "var(--primary-color)";
    const foreground = gtfsColor(departure.text_color) ?? "#ffffff";
    return html`
      <div class="scrim" @click=${() => this.closeDialog()}></div>
      <div class="dialog" role="dialog" aria-modal="true" aria-label=${departure.headsign}>
        <div class="header">
          <ha-icon-button
            .label=${t("close")}
            .path=${CLOSE}
            @click=${() => this.closeDialog()}
          ></ha-icon-button>
          <div class="heading">
            <span class="line" style="background:${background};color:${foreground}">${badge(departure)}</span>
            <h2>${departure.headsign}</h2>
          </div>
          ${this._renderStatus()}
        </div>
        <div class="body">
          ${this._train
            ? this._renderItems()
            : html`<div class="message">${this._error ? t("train_error") : t("loading")}</div>`}
        </div>
        ${this._renderFooter()}
      </div>
    `;
  }

  /** The route's realtime feed is fresh. */
  private _feedLive(): boolean {
    if (!this._params || !this.hass) return false;
    return isLive(this.hass.states[this._params.entity]?.attributes, this._now);
  }

  /** Live: the feed is fresh and says something about this train (as on the card). */
  private _live(): boolean {
    return !!this._train?.departure.realtime && this._feedLive();
  }

  private _position(): number {
    const train = this._train;
    if (!train || train.departure.cancelled) return -1;
    return trainPosition(train.stops, this._now, this._live());
  }

  private _renderStatus(): TemplateResult | typeof nothing {
    const t = translator(this.hass);
    const train = this._train;
    if (!train) return nothing;
    if (train.departure.cancelled) return html`<div class="status late">${t("cancelled")}</div>`;
    if (!this._feedLive()) return html`<div class="status scheduled">${t("no_live_data")}</div>`;
    if (!this._live()) return html`<div class="status scheduled">${t("scheduled")}</div>`;
    const delay = headerDelay(train.stops, train.board, train.alight, this._position()) ?? 0;
    return delay > 0
      ? html`<div class="status late">${t("delay_min", { n: delay })}</div>`
      : html`<div class="status on-time">${t("on_time")}</div>`;
  }

  private _renderItems(): TemplateResult {
    const train = this._train!;
    const items = trainItems(
      train.stops,
      train.board,
      train.alight,
      this._position(),
      this._expanded,
      this._live(),
      train.departure.cancelled,
    );
    return html`${items.map((item) =>
      item.kind === "stop" ? this._renderStop(item) : this._renderToggle(item),
    )}`;
  }

  private _renderToggle(item: Extract<Item, { kind: "toggle" }>): TemplateResult {
    const t = translator(this.hass);
    const labels = {
      earlier: t(item.count === 1 ? "earlier_stop" : "earlier_stops", { n: item.count }),
      hide_earlier: t("hide_earlier"),
      middle: t("stops_between", { n: item.count }),
      more: t(item.count === 1 ? "more_stop" : "more_stops", { n: item.count }),
      fewer: t("fewer_stops"),
    };
    const up = item.toggle === "earlier" || item.toggle === "fewer";
    const change: Record<typeof item.toggle, Partial<Expanded>> = {
      earlier: { earlier: true },
      hide_earlier: { earlier: false },
      middle: { middle: true },
      more: { more: true },
      fewer: { more: false },
    };
    return html`<button
      class="toggle ${item.toggle} ${item.travelled ? "travelled" : ""}"
      @click=${() => (this._expanded = { ...this._expanded, ...change[item.toggle] })}
    >
      <span></span>
      <span class="rail-cell"
        ><span class="rail"></span>${item.trainHere
          ? html`<span class="train at-toggle">${icon(TRAIN, 16)}</span>`
          : html`<span class="chevron">${icon(up ? CHEVRON_UP : CHEVRON_DOWN, 18)}</span>`}</span
      >
      <span class="toggle-label">${labels[item.toggle]}</span>
    </button>`;
  }

  private _renderStop(item: StopItem): TemplateResult {
    const t = translator(this.hass);
    const train = this._train!;
    const cancelled = train.departure.cancelled;
    const live = this._live() && !cancelled;
    const stop = item.stop;
    const delay = live ? ((item.index > train.board ? arrivalDelay(stop) : stop.delay) ?? 0) : 0;
    const timeClass =
      item.passed || stop.skipped
        ? "passed"
        : cancelled
          ? "late"
          : delay > 0
            ? "late"
            : live
              ? "on-time"
              : "";
    const struck = cancelled || stop.skipped;
    const note = stop.skipped ? t("skipped") : cancelled && item.index === train.board ? t("cancelled") : "";
    const platform = live && stop.platform;
    return html`<div class="stop ${item.key ? "key" : ""} ${item.passed ? "is-passed" : ""}">
      <div class="time ${timeClass} ${struck ? "struck" : ""}">
        ${item.time ? formatTime(this.hass!, item.time) : ""}
      </div>
      <div class="rail-cell">
        <span class="rail top ${item.first ? "none" : item.travelledAbove ? "travelled" : ""}"></span>
        <span class="rail bottom ${item.last ? "none" : item.travelledBelow ? "travelled" : ""}"></span>
        <span class="dot ${item.passed ? "travelled" : ""} ${stop.skipped ? "skipped" : ""}"></span>
        ${item.trainHere ? html`<span class="train">${icon(TRAIN, 16)}</span>` : nothing}
      </div>
      <div class="text">
        <div class="name ${stop.skipped ? "struck" : ""}">${stop.name}</div>
        ${note ? html`<div class="note late">${note}</div>` : nothing}
      </div>
      <div class="platform-cell">
        ${platform
          ? html`<span class="platform ${item.passed ? "passed" : ""}">${stop.platform}</span>`
          : nothing}
      </div>
    </div>`;
  }

  private _renderFooter(): TemplateResult {
    const t = translator(this.hass);
    const train = this._train;
    const cancelled = !!train?.departure.cancelled;
    if (train?.following === "train") {
      const onBoard = this._position() >= train.board;
      return html`<div class="footer">
        <div class="following">
          <ha-button
            appearance="filled"
            variant="neutral"
            size="s"
            title=${t("stop_following")}
            ?disabled=${this._busy}
            @click=${() => this._follow(false)}
            ><ha-svg-icon .path=${BELL}></ha-svg-icon
          ></ha-button>
          <div>
            <div class="following-title">${t("following")}</div>
            <div class="following-sub">
              ${onBoard
                ? t("following_until", { station: train.stops[train.alight]?.name ?? "" })
                : t("following_train", { station: train.stops[train.board]?.name ?? "" })}
            </div>
          </div>
        </div>
      </div>`;
    }
    return html`<div class="footer">
      <ha-button ?disabled=${!train || cancelled || this._busy} @click=${() => this._follow(true)}>
        <ha-svg-icon slot="start" .path=${BELL_OUTLINE}></ha-svg-icon>
        ${t("follow_train")}
      </ha-button>
    </div>`;
  }

  static override styles = css`
    :host {
      position: fixed;
      inset: 0;
      z-index: 8;
      display: flex;
      align-items: center;
      justify-content: center;
      font-family: var(--ha-font-family-body, Roboto, sans-serif);
    }
    .scrim {
      position: absolute;
      inset: 0;
      background: var(--ha-dialog-scrim-color, rgba(0, 0, 0, 0.32));
    }
    .dialog {
      position: relative;
      width: min(440px, 95vw);
      max-height: 90vh;
      display: flex;
      flex-direction: column;
      background: var(--ha-dialog-surface-background, var(--card-background-color, #fff));
      color: var(--primary-text-color);
      border-radius: var(--ha-dialog-border-radius, 28px);
      box-shadow: 0 8px 28px rgba(0, 0, 0, 0.28);
      overflow: hidden;
    }
    @media (max-width: 450px) {
      .dialog {
        width: 100vw;
        max-height: 100vh;
        height: 100%;
        border-radius: 0;
      }
    }
    svg {
      fill: currentColor;
      display: block;
    }
    button {
      font-family: inherit;
    }
    .header {
      display: flex;
      align-items: center;
      gap: 4px;
      padding: 12px 20px 8px 8px;
    }
    .heading {
      flex: 1;
      min-width: 0;
      display: flex;
      align-items: center;
      gap: 12px;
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
      font-weight: 700;
      flex: none;
    }
    h2 {
      margin: 0;
      font-size: 20px;
      font-weight: 500;
      line-height: 28px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .status {
      flex: none;
      font-size: 14px;
      font-weight: 700;
      font-variant-numeric: tabular-nums;
    }
    .late {
      color: var(--error-color);
    }
    .on-time {
      color: var(--success-color);
    }
    .passed {
      color: var(--disabled-text-color);
    }
    .body {
      overflow-y: auto;
      padding: 4px 0 8px;
    }
    .message {
      padding: 16px 24px;
      color: var(--secondary-text-color);
    }
    .stop,
    .toggle {
      display: grid;
      grid-template-columns: 48px 24px minmax(0, 1fr) auto;
      column-gap: 12px;
      align-items: stretch;
      padding: 0 24px;
      box-sizing: border-box;
      width: 100%;
    }
    .stop {
      min-height: 44px;
    }
    .toggle {
      height: 40px;
      border: none;
      background: transparent;
      cursor: pointer;
      text-align: left;
      color: inherit;
    }
    .toggle:hover {
      background: rgba(127, 127, 127, 0.08);
    }
    .toggle-label {
      display: flex;
      align-items: center;
      font-size: 14px;
      font-weight: 500;
      color: var(--primary-color);
    }
    .time {
      display: flex;
      align-items: center;
      font-size: 14px;
      font-variant-numeric: tabular-nums;
    }
    .key .time,
    .key .name {
      font-weight: 700;
    }
    .struck {
      text-decoration: line-through;
    }
    .rail-cell {
      position: relative;
    }
    .rail {
      position: absolute;
      left: 11px;
      width: 2px;
      background: var(--divider-color);
    }
    .rail.top {
      top: 0;
      height: 50%;
    }
    .rail.bottom {
      top: 50%;
      bottom: 0;
    }
    .rail.none {
      background: transparent;
    }
    .rail.travelled,
    .travelled .rail {
      background: var(--gtfs-commute-train, var(--primary-color));
    }
    .toggle .rail {
      top: 0;
      bottom: 0;
    }
    /* The list starts or ends with a toggle: no rail beyond it. */
    .toggle.earlier .rail {
      top: 50%;
    }
    .toggle.more .rail {
      bottom: 50%;
    }
    /* Closing toggles stand apart from the stops: only the chevron. */
    .toggle.hide_earlier .rail,
    .toggle.fewer .rail {
      display: none;
    }
    .dot {
      position: absolute;
      left: 12px;
      top: 50%;
      width: 10px;
      height: 10px;
      transform: translate(-50%, -50%);
      box-sizing: border-box;
      border-radius: 50%;
      border: 2px solid var(--divider-color);
      background: var(--ha-dialog-surface-background, var(--card-background-color, #fff));
    }
    .key .dot {
      width: 14px;
      height: 14px;
      border-color: var(--primary-text-color);
      background: var(--primary-text-color);
    }
    .dot.travelled {
      border-color: var(--gtfs-commute-train, var(--primary-color));
    }
    .key .dot.travelled {
      background: var(--gtfs-commute-train, var(--primary-color));
    }
    .dot.skipped {
      border-color: var(--disabled-text-color);
    }
    .chevron {
      position: absolute;
      left: 0;
      top: 8px;
      width: 24px;
      height: 24px;
      box-sizing: border-box;
      border-radius: 12px;
      border: 2px solid var(--divider-color);
      background: var(--ha-dialog-surface-background, var(--card-background-color, #fff));
      color: var(--divider-color);
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .travelled .chevron {
      border-color: var(--gtfs-commute-train, var(--primary-color));
      color: var(--gtfs-commute-train, var(--primary-color));
    }
    .train.at-toggle {
      top: 8px;
      bottom: auto;
    }
    .train {
      position: absolute;
      left: 0;
      bottom: -12px;
      width: 24px;
      height: 24px;
      border-radius: 12px;
      background: var(--gtfs-commute-train, var(--primary-color));
      color: #fff;
      display: flex;
      align-items: center;
      justify-content: center;
      z-index: 1;
    }
    .text {
      min-width: 0;
      display: flex;
      flex-direction: column;
      justify-content: center;
      padding: 4px 0;
    }
    .name {
      font-size: 14px;
      line-height: 20px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .is-passed .name {
      color: var(--disabled-text-color);
    }
    .note {
      font-size: 12px;
      line-height: 16px;
      font-weight: 500;
    }
    .platform-cell {
      display: flex;
      align-items: center;
    }
    .platform {
      width: 24px;
      height: 24px;
      box-sizing: border-box;
      border: 1.5px solid var(--success-color);
      border-radius: 4px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 13px;
      font-weight: 500;
      color: var(--success-color);
      font-variant-numeric: tabular-nums;
    }
    .platform.passed {
      border-color: var(--disabled-text-color);
      color: var(--disabled-text-color);
    }
    .footer {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 12px 24px 20px;
      min-height: 48px;
      border-top: 1px solid var(--divider-color);
    }
    .following {
      flex: 1;
      min-width: 0;
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .status.scheduled {
      color: var(--secondary-text-color);
    }
    .line .number {
      margin-left: 4px;
      font-weight: 400;
    }
    .following-title {
      font-size: var(--ha-font-size-m, 14px);
      font-weight: var(--ha-font-weight-medium, 500);
      line-height: 20px;
      color: var(--primary-text-color);
    }
    .following-sub {
      font-size: 12px;
      line-height: 16px;
      color: var(--secondary-text-color);
    }
  `;
}

defineElement(DIALOG_TAG, GtfsCommuteTrainDialog);

/** Open the dialog of a train (appended to the page, above the dashboard). */
export function openTrainDialog(params: TrainDialogParams): void {
  const Dialog = customElements.get(DIALOG_TAG) as (new () => GtfsCommuteTrainDialog) | undefined;
  if (!Dialog) return;
  document.querySelectorAll(DIALOG_TAG).forEach((old) => old.remove());
  const dialog = new Dialog();
  if (params.trainColor) dialog.style.setProperty("--gtfs-commute-train", params.trainColor);
  document.body.appendChild(dialog);
  dialog.showDialog(params);
}
