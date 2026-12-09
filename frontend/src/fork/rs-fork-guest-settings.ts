import { LitElement, html, nothing } from "lit";
import { property, state } from "lit/decorators.js";
import type { HomeAssistant } from "../types";
import { tokens } from "../styles/tokens";
import "../components/shared/rs-list-row";
import { GUEST_SWITCH, isAdmin, loadForkConfig, saveForkSection, type ForkConfig } from "./config";
import { formatShortDate, ft, type ForkKey } from "./i18n";
import { forkFormStyles, forkGuestExtraStyles } from "./styles";
import { toPayload, validateGuest, type GuestRoomDraft } from "./guest-validate";

const SAVE_DELAY_MS = 600;
const MAX_ROOMS = 100;

/**
 * "Guest mode" settings (admins only): the switch, the guest rooms with their guest schedule
 * and the optional end date (inclusive). Saves by itself once valid.
 */
export class RsForkGuestSettings extends LitElement {
  @property({ attribute: false }) public hass!: HomeAssistant;
  @state() private _loaded = false;
  @state() private _rooms: GuestRoomDraft[] = [];
  @state() private _end: string | null = null;
  @state() private _dirty = false;
  @state() private _saveFailed = false;
  private _config: ForkConfig | null = null;
  private _roomMindAreas: Set<string> | null = null;
  private _requested = false;
  private _timer?: ReturnType<typeof setTimeout>;

  static styles = [tokens, forkFormStyles, forkGuestExtraStyles];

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
    try {
      const res = await this.hass.callWS<{ rooms?: Record<string, unknown> }>({
        type: "roommind/rooms/list",
      });
      this._roomMindAreas = new Set(Object.keys(res?.rooms ?? {}));
    } catch {
      this._roomMindAreas = null;
    }
    const g = config.guest;
    this._rooms = g.guest_rooms.map((area_id) => ({
      area_id,
      schedule: g.guest_schedules[area_id] ?? "",
    }));
    this._end = g.end_date;
    this._loaded = true;
  }

  private get _l(): string {
    return this.hass.language;
  }

  private _t(key: ForkKey, params?: Record<string, string | number>): string {
    return ft(key, this._l, params);
  }

  private _edit(next: GuestRoomDraft[], end: string | null = this._end): void {
    this._rooms = next;
    this._end = end;
    this._dirty = true;
    this._saveFailed = false;
    if (this._timer) clearTimeout(this._timer);
    this._timer = undefined;
    if (!validateGuest(next, end).valid) return;
    this._timer = setTimeout(() => {
      this._timer = undefined;
      void this._flush();
    }, SAVE_DELAY_MS);
  }

  private async _flush(): Promise<void> {
    if (!validateGuest(this._rooms, this._end).valid) return;
    const result = await saveForkSection(this.hass, "guest", toPayload(this._rooms, this._end));
    this._config = result.ok ? result.config : this._config;
    this._saveFailed = !result.ok;
  }

  private _excludedAreas(): string[] {
    const picked = this._rooms.map((r) => r.area_id).filter(Boolean);
    const known = this._roomMindAreas;
    if (!known) return picked;
    const others = Object.keys(this.hass.areas ?? {}).filter((id) => !known.has(id));
    return [...picked, ...others];
  }

  private _toggle(e: CustomEvent<boolean>): void {
    void this.hass.callService("switch", e.detail ? "turn_on" : "turn_off", {
      entity_id: GUEST_SWITCH,
    });
  }

  render() {
    if (!this.hass || !isAdmin(this.hass) || !this._loaded) return nothing;
    const { valid, errors } = validateGuest(this._rooms, this._end);
    const showErrors = this._dirty && !valid;
    const sw = this.hass.states[GUEST_SWITCH];
    const on = sw?.state === "on";
    const hasRooms = (this._config?.guest.guest_rooms.length ?? 0) > 0;
    const missing = this._rooms.some((r) => r.schedule && !this.hass.states[r.schedule]);
    return html`
      <ha-card>
        <rs-list-row
          switch
          wrap
          .heading=${this._t("fork.guest.title")}
          .secondary=${this._t(!hasRooms ? "fork.guest.switch_disabled_hint" : sw ? "fork.guest.switch_hint" : "fork.guest.pending")}
          .checked=${on}
          .disabled=${!sw || !hasRooms}
          @toggle-changed=${this._toggle}
        ></rs-list-row>
        ${on ? this._renderActive() : nothing}
        ${
          showErrors || this._saveFailed
            ? html`<div class="body">
                <div class="banner error" role="alert">
                  <ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon>
                  <div>
                    <b>${this._t(showErrors ? "fork.guest.err.banner" : "fork.guest.err.save")}</b>
                    ${showErrors ? html`<span>${this._t("fork.guest.err.banner_hint")}</span>` : nothing}
                  </div>
                </div>
              </div>`
            : missing
              ? html`<div class="body">
                  <div class="banner warn" role="status">
                    <ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon>
                    <div>
                      <b>${this._t("fork.guest.warn.banner")}</b>
                      <span>${this._t("fork.guest.warn.banner_hint")}</span>
                    </div>
                  </div>
                </div>`
              : nothing
        }
      </ha-card>
      <ha-card>
        <div class="body">
          <div class="group-head">
            <div class="grow">
              <h4>${this._t("fork.guest.rooms")}</h4>
              <p>${this._t("fork.guest.rooms_hint")}</p>
            </div>
          </div>
          ${this._rooms.length === 0 ? this._renderEmpty() : this._rooms.map((r, i) => this._renderRoom(r, i, showErrors, errors))}
          ${
            this._rooms.length > 0 && this._rooms.length < MAX_ROOMS
              ? html`<button class="text" type="button" @click=${this._addRoom}>
                  <ha-icon icon="mdi:plus" aria-hidden="true"></ha-icon
                  >${this._t("fork.guest.add_room")}
                </button>`
              : nothing
          }
        </div>
      </ha-card>
      <ha-card>
        <div class="body">
          <div>
            <h4>${this._t("fork.guest.end")}</h4>
            <p>${this._t("fork.guest.end_hint")}</p>
          </div>
          <label class="date ${showErrors && errors.endPast ? "bad" : ""}">
            <span>${this._t("fork.guest.end_date")}</span>
            <input
              type="date"
              .value=${this._end ?? ""}
              aria-invalid=${showErrors && errors.endPast ? "true" : "false"}
              @change=${(e: Event) => this._edit(this._rooms, (e.target as HTMLInputElement).value || null)}
            />
          </label>
          ${
            showErrors && errors.endPast
              ? html`<p class="msg error">
                  <ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon
                  >${this._t("fork.guest.err.end_past")}
                </p>`
              : nothing
          }
          ${
            this._end
              ? html`<button
                  class="text"
                  type="button"
                  @click=${() => this._edit(this._rooms, null)}
                >
                  ${this._t("fork.guest.end_clear")}
                </button>`
              : nothing
          }
        </div>
      </ha-card>
      <p class="note">
        <ha-icon icon="mdi:information" aria-hidden="true"></ha-icon
        >${this._t("fork.guest.rules_note")}
      </p>
    `;
  }

  private _addRoom = () => {
    this._edit([...this._rooms, { area_id: "", schedule: "" }]);
  };

  private _renderActive() {
    const date = this._end ? formatShortDate(this._end, this._l, true) : null;
    return html`<div class="body">
      <div class="banner ok" role="status">
        <ha-icon icon="mdi:check-circle" aria-hidden="true"></ha-icon>
        <div>
          <b
            >${date ? this._t("fork.guest.active_until", { date }) : this._t("fork.guest.active")}</b
          >
        </div>
      </div>
    </div>`;
  }

  private _renderEmpty() {
    return html`<div class="empty">
      <span class="avatar big"><ha-icon icon="mdi:bed" aria-hidden="true"></ha-icon></span>
      <b>${this._t("fork.guest.empty_title")}</b>
      <p>${this._t("fork.guest.empty_hint")}</p>
      <button class="outline" type="button" @click=${this._addRoom}>
        <ha-icon icon="mdi:plus" aria-hidden="true"></ha-icon>${this._t("fork.guest.add_room")}
      </button>
    </div>`;
  }

  private _renderRoom(
    room: GuestRoomDraft,
    i: number,
    showErrors: boolean,
    errors: ReturnType<typeof validateGuest>["errors"],
  ) {
    const err = showErrors ? errors.rooms[i] : undefined;
    const name = room.area_id
      ? (this.hass.areas?.[room.area_id]?.name ?? room.area_id)
      : this._t("fork.guest.room_pick");
    const missing = room.schedule && !this.hass.states[room.schedule];
    const patch = (change: Partial<GuestRoomDraft>) =>
      this._edit(this._rooms.map((r, j) => (j === i ? { ...r, ...change } : r)));
    return html`<section class="room" aria-label=${name}>
      <header>
        <span class="avatar"><ha-icon icon="mdi:bed" aria-hidden="true"></ha-icon></span>
        <div class="grow"><b>${name}</b><span>${this._t("fork.guest.room_label")}</span></div>
        <button
          class="icon"
          type="button"
          aria-label=${this._t("fork.guest.room_remove")}
          @click=${() => this._edit(this._rooms.filter((_, j) => j !== i))}
        >
          <ha-icon icon="mdi:close" aria-hidden="true"></ha-icon>
        </button>
      </header>
      ${
        room.area_id === ""
          ? html`<ha-area-picker
                class=${err?.room ? "bad" : ""}
                .hass=${this.hass}
                .noAdd=${true}
                .label=${this._t("fork.guest.room_label")}
                .excludeAreas=${this._excludedAreas()}
                @value-changed=${(e: CustomEvent) => patch({ area_id: (e.detail?.value as string) ?? "" })}
              ></ha-area-picker>
              ${err?.room ? html`<p class="msg error"><ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon>${this._t("fork.guest.err.no_room")}</p>` : nothing}`
          : nothing
      }
      <ha-entity-picker
        class=${err?.schedule ? "bad" : missing ? "warn" : ""}
        .hass=${this.hass}
        .value=${room.schedule}
        .includeDomains=${["schedule"]}
        .label=${this._t("fork.guest.schedule")}
        @value-changed=${(e: CustomEvent) => {
          const v = (e.detail?.value as string) ?? "";
          if (v !== room.schedule) patch({ schedule: v });
        }}
      ></ha-entity-picker>
      ${
        err?.schedule
          ? html`<p class="msg error">
              <ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon
              >${this._t("fork.guest.err.no_schedule")}
            </p>`
          : missing
            ? html`<p class="msg warn">
                <ha-icon icon="mdi:alert" aria-hidden="true"></ha-icon
                >${this._t("fork.guest.warn.schedule_missing")}
              </p>`
            : nothing
      }
    </section>`;
  }
}

// The panel and the dashboard card bundles each carry this element: the first one loaded wins.
if (!customElements.get("rs-fork-guest-settings"))
  customElements.define("rs-fork-guest-settings", RsForkGuestSettings);
