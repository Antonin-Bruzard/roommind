import { LitElement, html, css, nothing } from "lit";
import { property, state } from "lit/decorators.js";
import type { HomeAssistant } from "../types";
import { tokens } from "../styles/tokens";
import { CONFIG_CHANGED, isAdmin, loadForkConfig, type ForkConfig } from "./config";
import { formatShortDate, formatWakeTime, ft } from "./i18n";
import { earliestWake, guestModeOn, guestSwitchAttributes } from "./wake-state";

/**
 * Pills of the fork on a room card or hero: guest mode (everyone, while the switch is on
 * and the room is a guest room) and the retained wake-up (admins only, time but never a
 * name). A non-admin never triggers a fork command and never sees a person or a wake-up.
 */
export class RsForkPills extends LitElement {
  @property({ attribute: false }) public hass!: HomeAssistant;
  @property({ type: String, attribute: "area-id" }) public areaId = "";
  @state() private _config: ForkConfig | null = null;
  private _requested = false;

  static styles = [
    tokens,
    css`
      :host {
        display: contents;
      }

      .pills {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-top: var(--rs-space-3);
      }

      .pill {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        max-width: 100%;
        box-sizing: border-box;
        height: 24px;
        padding: 0 10px 0 8px;
        border-radius: 12px;
        font-size: var(--rs-font-sm);
        font-weight: 500;
        white-space: nowrap;
        --mdc-icon-size: 14px;
      }

      .pill span {
        overflow: hidden;
        text-overflow: ellipsis;
      }

      .wake {
        color: var(--rs-warn-text);
        background: color-mix(in srgb, var(--rs-warn) 16%, transparent);
      }

      .guest {
        color: var(--primary-text-color);
        background: color-mix(in srgb, var(--primary-color) 14%, transparent);
      }

      .guest ha-icon {
        color: var(--primary-color);
      }

      .wake ha-icon {
        color: var(--rs-warn);
      }
    `,
  ];

  connectedCallback(): void {
    super.connectedCallback();
    window.addEventListener(CONFIG_CHANGED, this._reload);
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    window.removeEventListener(CONFIG_CHANGED, this._reload);
  }

  protected updated(): void {
    if (!this._requested && this.hass && isAdmin(this.hass)) {
      this._requested = true;
      void this._load(false);
    }
  }

  private _reload = () => {
    if (this.hass && isAdmin(this.hass)) void this._load(true);
  };

  private async _load(force: boolean): Promise<void> {
    this._config = await loadForkConfig(this.hass, force);
  }

  private _guestPill(l: string) {
    if (!guestModeOn(this.hass)) return nothing;
    const attrs = guestSwitchAttributes(this.hass);
    const rooms = this._config?.guest.guest_rooms ?? attrs.rooms;
    if (!rooms?.includes(this.areaId)) return nothing;
    const end = this._config ? this._config.guest.end_date : attrs.endDate;
    const date = end ? formatShortDate(end, l) : null;
    const text = date ? ft("fork.hero.guest", l, { date }) : ft("fork.hero.guest_open", l);
    return html`<span class="pill guest"
      ><ha-icon icon="mdi:bed" aria-hidden="true"></ha-icon><span>${text}</span></span
    >`;
  }

  private _wakePill(l: string) {
    if (!isAdmin(this.hass)) return nothing;
    const room = this._config?.wake.rooms[this.areaId];
    if (!room?.persons.length) return nothing;
    const wake = earliestWake(
      this.hass,
      room.persons.map((p) => p.person_entity),
    );
    const time = wake ? formatWakeTime(wake.time, l, this.hass.config.time_zone) : null;
    if (!time) return nothing;
    return html`<span class="pill wake"
      ><ha-icon icon="mdi:alarm" aria-hidden="true"></ha-icon
      ><span>${ft("fork.hero.wake_admin", l, { time })}</span></span
    >`;
  }

  render() {
    if (!this.hass || !this.areaId) return nothing;
    const l = this.hass.language;
    const guest = this._guestPill(l);
    const wake = this._wakePill(l);
    if (guest === nothing && wake === nothing) return nothing;
    return html`<div class="pills">${guest}${wake}</div>`;
  }
}

// The panel and the dashboard card bundles each carry this element: the first one loaded wins.
if (!customElements.get("rs-fork-pills")) customElements.define("rs-fork-pills", RsForkPills);
