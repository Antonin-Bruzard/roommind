import { LitElement, html, nothing } from "lit";
import { property, state } from "lit/decorators.js";
import type { HomeAssistant } from "../types";
import { tokens } from "../styles/tokens";
import "../components/shared/rs-list-row";
import "../components/shared/rs-stepper";
import "../components/shared/rs-confirm-dialog";
import {
  DEFAULT_WAKE_ROOM,
  isAdmin,
  loadForkConfig,
  saveForkSection,
  type ForkConfig,
  type ForkWakeRoom,
} from "./config";
import { clock, formatWakeTime, ft, type ForkKey } from "./i18n";
import { forkFormStyles } from "./styles";
import {
  MAX_PERSONS,
  MAX_SOURCES,
  MIN_COMFORT_MAX,
  MIN_COMFORT_MIN,
  validateWakeRoom,
} from "./wake-validate";
import {
  earliestWake,
  personName,
  timestampState,
  wakeSensorId,
  isWakeSource,
  isHome,
} from "./wake-state";

const SAVE_DELAY_MS = 600;

type SourceProblem = "unavailable" | "missing" | null;

/**
 * "Wake-up" card of the room page (admins only): people, a list of wake-up sources per
 * person, morning window and minimum comfort time. Saves by itself once the room is valid
 * and never writes while a field is wrong.
 */
export class RsForkWakeCard extends LitElement {
  @property({ attribute: false }) public hass!: HomeAssistant;
  @property({ type: String, attribute: "room-id" }) public roomId = "";
  @state() private _config: ForkConfig | null = null;
  @state() private _room: ForkWakeRoom = structuredClone(DEFAULT_WAKE_ROOM);
  @state() private _enabled = true;
  @state() private _confirmOff = false;
  @state() private _dirty = false;
  @state() private _addingPerson = false;
  @state() private _saveFailed = false;
  private _requested = false;
  private _timer?: ReturnType<typeof setTimeout>;

  static styles = [tokens, forkFormStyles];

  disconnectedCallback(): void {
    super.disconnectedCallback();
    if (this._timer) {
      clearTimeout(this._timer);
      this._timer = undefined;
      void this._flush();
    }
  }

  protected updated(): void {
    if (!this._requested && this.hass && isAdmin(this.hass)) {
      this._requested = true;
      void this._load();
    }
  }

  private async _load(): Promise<void> {
    const config = await loadForkConfig(this.hass, true);
    if (!config) return;
    this._config = config;
    const stored = config.wake.rooms[this.roomId];
    this._room = stored ? structuredClone(stored) : structuredClone(DEFAULT_WAKE_ROOM);
  }

  private get _l(): string {
    return this.hass.language;
  }

  private _t(key: ForkKey, params?: Record<string, string | number>): string {
    return ft(key, this._l, params);
  }

  // --- editing ---------------------------------------------------------------------------

  private _edit(mutate: (room: ForkWakeRoom) => void): void {
    const next = structuredClone(this._room);
    mutate(next);
    this._room = next;
    this._dirty = true;
    this._saveFailed = false;
    this._schedule();
  }

  private _schedule(): void {
    if (this._timer) clearTimeout(this._timer);
    this._timer = undefined;
    if (!this._enabled || !validateWakeRoom(this._room).valid) return;
    this._timer = setTimeout(() => {
      this._timer = undefined;
      void this._flush();
    }, SAVE_DELAY_MS);
  }

  private async _flush(): Promise<void> {
    if (!this._config || !this._enabled || !validateWakeRoom(this._room).valid) return;
    await this._write({ ...this._config.wake.rooms, [this.roomId]: this._room });
  }

  private async _write(rooms: Record<string, ForkWakeRoom>): Promise<void> {
    const result = await saveForkSection(this.hass, "wake", { rooms });
    if (result.ok) {
      this._config = result.config;
      this._saveFailed = false;
    } else {
      this._saveFailed = true;
    }
  }

  private async _toggle(e: CustomEvent<boolean>): Promise<void> {
    if (!e.detail && this._config?.wake.rooms[this.roomId]) {
      // The room has a saved configuration: ask before deleting it.
      this._confirmOff = true;
      (e.target as { checked?: boolean }).checked = true;
      return;
    }
    await this._applyToggle(e.detail);
  }

  private async _confirmDisable(): Promise<void> {
    this._confirmOff = false;
    await this._applyToggle(false);
  }

  private async _applyToggle(enabled: boolean): Promise<void> {
    if (this._timer) clearTimeout(this._timer);
    this._timer = undefined;
    if (!this._config) {
      this._enabled = enabled;
      return;
    }
    if (enabled) {
      this._enabled = true;
      await this._flush();
      return;
    }
    // Turning off deletes the saved room: stay on (with the error visible) until the server agrees.
    const others = { ...this._config.wake.rooms };
    delete others[this.roomId];
    await this._write(others);
    if (!this._saveFailed) this._enabled = false;
  }

  private _addPerson(entity: string): void {
    this._addingPerson = false;
    if (!entity || this._room.persons.some((p) => p.person_entity === entity)) return;
    this._edit((r) => r.persons.push({ person_entity: entity, sources: [""] }));
  }

  // --- reads -----------------------------------------------------------------------------

  private _problem(entity: string): SourceProblem {
    if (!entity) return null;
    const st = this.hass.states[entity];
    if (!st) return "missing";
    return st.state === "unavailable" ? "unavailable" : null;
  }

  private _present(entity: string): boolean {
    return isHome(this.hass, entity);
  }

  // --- render ----------------------------------------------------------------------------

  render() {
    if (!this.hass || !isAdmin(this.hass) || !this._config) return nothing;
    const { valid, errors } = validateWakeRoom(this._room);
    const showErrors = this._dirty && !valid;
    return html`<ha-card>
      <rs-list-row
        switch
        wrap
        icon="mdi:alarm"
        .iconColor=${"var(--primary-color)"}
        .heading=${this._t("fork.wake.title")}
        .secondary=${this._t("fork.wake.hint")}
        .checked=${this._enabled}
        @toggle-changed=${this._toggle}
      ></rs-list-row>
      ${this._enabled ? html`<div class="body">${this._renderBody(showErrors, errors)}</div>` : nothing}
      ${
        this._confirmOff
          ? html`<rs-confirm-dialog
              open
              icon="mdi:alarm-off"
              .heading=${this._t("fork.wake.off_title")}
              .message=${this._t("fork.wake.off_body")}
              .confirmLabel=${this._t("fork.wake.off_confirm")}
              @cancel=${() => (this._confirmOff = false)}
              @confirm=${() => void this._confirmDisable()}
            ></rs-confirm-dialog>`
          : nothing
      }
    </ha-card>`;
  }

  private _renderBanner(showErrors: boolean) {
    const persons = this._room.persons;
    if (showErrors || this._saveFailed) {
      return html`<div class="banner error" role="alert">
        <ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon>
        <div>
          <b
            >${this._t(this._saveFailed && !showErrors ? "fork.wake.err.save" : "fork.wake.err.banner")}</b
          >
          ${showErrors ? html`<span>${this._t("fork.wake.err.banner_hint")}</span>` : nothing}
        </div>
      </div>`;
    }
    const wake = earliestWake(
      this.hass,
      persons.map((p) => p.person_entity),
    );
    const time = wake ? formatWakeTime(wake.time, this._l, this.hass.config.time_zone) : null;
    if (wake && time) {
      return html`<div class="banner info" role="status">
        <ha-icon icon="mdi:alarm" aria-hidden="true"></ha-icon>
        <div>
          <b
            >${this._t("fork.wake.preview.active", { time, name: personName(this.hass, wake.person) })}</b
          >
          <span>${this._t("fork.wake.preview.active_hint", { time })}</span>
        </div>
      </div>`;
    }
    // Saved, but the server has not created the wake-up sensors yet.
    const saved = Boolean(this._config?.wake.rooms[this.roomId]);
    if (saved && persons.some((p) => !this.hass.states?.[wakeSensorId(p.person_entity)])) {
      return html`<div class="banner neutral" role="status">
        <ha-icon icon="mdi:timer-sand" aria-hidden="true"></ha-icon>
        <div><b>${this._t("fork.wake.pending")}</b></div>
      </div>`;
    }
    const broken = persons.find(
      (p) => p.sources.length > 0 && p.sources.every((s) => this._problem(s) !== null),
    );
    if (broken) {
      return html`<div class="banner warn" role="status">
        <ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon>
        <div>
          <b>${this._t("fork.wake.preview.none")}</b>
          <span
            >${this._t("fork.wake.warn.banner_hint", { name: personName(this.hass, broken.person_entity) })}</span
          >
        </div>
      </div>`;
    }
    return html`<div class="banner neutral" role="status">
      <ha-icon icon="mdi:alarm" aria-hidden="true"></ha-icon>
      <div>
        <b>${this._t("fork.wake.preview.none")}</b>
        <span
          >${this._t(persons.length ? "fork.wake.preview.none_hint" : "fork.wake.empty_hint")}</span
        >
      </div>
    </div>`;
  }

  private _renderBody(showErrors: boolean, errors: ReturnType<typeof validateWakeRoom>["errors"]) {
    const persons = this._room.persons;
    return html`
      ${this._renderBanner(showErrors)}
      <div class="group-head">
        <span class="badge"><ha-icon icon="mdi:account" aria-hidden="true"></ha-icon></span>
        <div>
          <h4>${this._t("fork.wake.people")}</h4>
          <p>${this._t("fork.wake.people_hint")}</p>
        </div>
      </div>
      ${persons.length === 0 ? this._renderEmpty() : persons.map((p, i) => this._renderPerson(p, i, showErrors, errors))}
      ${persons.length > 0 ? this._renderAddPerson() : nothing}
      <div class="group-head">
        <span class="badge"><ha-icon icon="mdi:clock-outline" aria-hidden="true"></ha-icon></span>
        <div>
          <h4>${this._t("fork.wake.window")}</h4>
          <p>${this._t("fork.wake.window_hint")}</p>
        </div>
      </div>
      <div class="times">
        ${this._timeField("fork.wake.window_start", this._room.window_start, "window_start", showErrors && errors.window ? false : undefined)}
        ${this._timeField("fork.wake.window_end", this._room.window_end, "window_end", showErrors && errors.window)}
      </div>
      ${showErrors && errors.window ? html`<p class="msg error"><ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon>${this._t("fork.wake.err.window_order")}</p>` : nothing}
      <div class="duration">
        <span class="badge"><ha-icon icon="mdi:timer-outline" aria-hidden="true"></ha-icon></span>
        <div class="grow">
          <h4>${this._t("fork.wake.min_comfort")}</h4>
          <p>${this._t("fork.wake.min_comfort_hint")}</p>
        </div>
        <rs-stepper
          class=${showErrors && errors.minutes ? "bad" : ""}
          .label=${this._t("fork.wake.min_comfort")}
          .language=${this._l}
          .value=${this._room.min_comfort_minutes}
          .min=${MIN_COMFORT_MIN}
          .max=${MIN_COMFORT_MAX}
          .step=${5}
          .display=${this._t("fork.wake.minutes", { value: this._room.min_comfort_minutes })}
          @value-changed=${(e: CustomEvent<{ value: number }>) =>
            this._edit((r) => {
              r.min_comfort_minutes = Math.round(e.detail.value);
            })}
        ></rs-stepper>
      </div>
      ${showErrors && errors.minutes ? html`<p class="msg error"><ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon>${this._t("fork.wake.err.min_range")}</p>` : nothing}
    `;
  }

  private _timeField(
    label: ForkKey,
    value: string,
    key: "window_start" | "window_end",
    bad?: boolean,
  ) {
    return html`<label class="time ${bad ? "bad" : ""}">
      <span>${this._t(label)}</span>
      <input
        type="time"
        .value=${clock(value)}
        aria-invalid=${bad ? "true" : "false"}
        @change=${(e: Event) => {
          const v = (e.target as HTMLInputElement).value;
          if (v) this._edit((r) => (r[key] = v));
        }}
      />
    </label>`;
  }

  private _renderEmpty() {
    return html`<div class="empty">
      <span class="avatar big"><ha-icon icon="mdi:account" aria-hidden="true"></ha-icon></span>
      <b>${this._t("fork.wake.empty_title")}</b>
      <p>${this._t("fork.wake.empty_hint")}</p>
      ${
        this._addingPerson
          ? this._personPicker()
          : html`<button class="outline" type="button" @click=${() => (this._addingPerson = true)}>
              <ha-icon icon="mdi:plus" aria-hidden="true"></ha-icon
              >${this._t("fork.wake.add_person")}
            </button>`
      }
    </div>`;
  }

  private _renderAddPerson() {
    if (this._room.persons.length >= MAX_PERSONS) return nothing;
    if (this._addingPerson) return this._personPicker();
    return html`<button class="text" type="button" @click=${() => (this._addingPerson = true)}>
      <ha-icon icon="mdi:plus" aria-hidden="true"></ha-icon>${this._t("fork.wake.add_person")}
    </button>`;
  }

  private _personPicker() {
    return html`<ha-entity-picker
      .hass=${this.hass}
      .includeDomains=${["person"]}
      .excludeEntities=${this._room.persons.map((p) => p.person_entity)}
      .label=${this._t("fork.wake.add_person")}
      @value-changed=${(e: CustomEvent) => this._addPerson((e.detail?.value as string) ?? "")}
    ></ha-entity-picker>`;
  }

  private _renderPerson(
    person: ForkWakeRoom["persons"][number],
    index: number,
    showErrors: boolean,
    errors: ReturnType<typeof validateWakeRoom>["errors"],
  ) {
    const home = this._present(person.person_entity);
    const name = personName(this.hass, person.person_entity);
    return html`<section class="person" aria-label=${name}>
      <header>
        <span class="avatar"><ha-icon icon="mdi:account" aria-hidden="true"></ha-icon></span>
        <div class="grow">
          <b>${name}</b>
          <span class=${home ? "ok" : "muted"}
            >${this._t(home ? "fork.wake.person_home" : "fork.wake.person_away")}</span
          >
        </div>
        <button
          class="icon"
          type="button"
          aria-label=${this._t("fork.wake.remove_person")}
          @click=${() => this._edit((r) => r.persons.splice(index, 1))}
        >
          <ha-icon icon="mdi:close" aria-hidden="true"></ha-icon>
        </button>
      </header>
      ${person.sources.map((source, s) => this._renderSource(person, index, source, s, home, showErrors && !!errors.sources[index]?.[s]))}
      ${
        person.sources.length < MAX_SOURCES
          ? html`<button
              class="text"
              type="button"
              @click=${() => this._edit((r) => r.persons[index].sources.push(""))}
            >
              <ha-icon icon="mdi:plus" aria-hidden="true"></ha-icon
              >${this._t("fork.wake.source_add")}
            </button>`
          : nothing
      }
    </section>`;
  }

  private _renderSource(
    person: ForkWakeRoom["persons"][number],
    p: number,
    source: string,
    s: number,
    home: boolean,
    bad: boolean,
  ) {
    const problem = this._problem(source);
    const stamp = source ? timestampState(this.hass, source) : null;
    const time = stamp ? formatWakeTime(stamp, this._l, this.hass.config.time_zone) : null;
    return html`<div class="source">
      <div class="source-row">
        <ha-entity-picker
          class=${bad ? "bad" : problem ? "warn" : ""}
          .hass=${this.hass}
          .value=${source}
          .includeDomains=${["sensor"]}
          .entityFilter=${isWakeSource}
          .excludeEntities=${person.sources.filter((_, i) => i !== s)}
          .label=${this._t("fork.wake.source_label")}
          .placeholder=${this._t("fork.wake.source_pick")}
          @value-changed=${(e: CustomEvent) => {
            const v = (e.detail?.value as string) ?? "";
            if (v !== source) this._edit((r) => (r.persons[p].sources[s] = v));
          }}
        ></ha-entity-picker>
        <button
          class="icon"
          type="button"
          aria-label=${this._t("fork.wake.source_remove")}
          @click=${() => this._edit((r) => r.persons[p].sources.splice(s, 1))}
        >
          <ha-icon icon="mdi:close" aria-hidden="true"></ha-icon>
        </button>
      </div>
      ${
        bad
          ? html`<p class="msg error">
              <ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon
              >${this._t(!source ? (person.sources.every((x) => !x) ? "fork.wake.err.no_source" : "fork.wake.err.source_empty") : "fork.wake.err.source_invalid")}
            </p>`
          : problem
            ? html`<p class="msg warn">
                <ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon
                >${this._t(problem === "missing" ? "fork.wake.warn.missing" : "fork.wake.warn.unavailable")}
              </p>`
            : time
              ? html`<p class="msg">
                  ${this._t(home ? "fork.wake.source_next" : "fork.wake.source_ignored", { time })}
                </p>`
              : nothing
      }
    </div>`;
  }
}

// The panel and the dashboard card bundles each carry this element: the first one loaded wins.
if (!customElements.get("rs-fork-wake-card"))
  customElements.define("rs-fork-wake-card", RsForkWakeCard);
