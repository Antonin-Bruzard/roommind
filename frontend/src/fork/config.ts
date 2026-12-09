/**
 * Access to the fork configuration (`roommind/fork/config/*`, admin only: S6).
 *
 * A non-admin never calls these commands, and a refusal (`unauthorized`, fork not running)
 * is an answer, not an error: the caller gets `null` and renders nothing.
 */
import type { HomeAssistant } from "../types";

export interface ForkWakePerson {
  person_entity: string;
  sources: string[];
}

export interface ForkWakeRoom {
  persons: ForkWakePerson[];
  window_start: string;
  window_end: string;
  min_comfort_minutes: number;
}

export interface ForkGuestConfig {
  guest_rooms: string[];
  guest_schedules: Record<string, string>;
  end_date: string | null;
}

export interface ForkConfig {
  wake: { rooms: Record<string, ForkWakeRoom> };
  guest: ForkGuestConfig;
}

export type ForkSection = "wake" | "guest";

/** Fired on `window` after a successful write, so pills and cards reload. */
export const CONFIG_CHANGED = "roommind-fork-config-changed";
export const GUEST_SWITCH = "switch.roommind_guest_mode";
export const DEFAULT_WAKE_ROOM: ForkWakeRoom = {
  persons: [],
  window_start: "04:00:00",
  window_end: "11:00:00",
  min_comfort_minutes: 60,
};

export function isAdmin(hass: Pick<HomeAssistant, "user"> | undefined): boolean {
  return hass?.user?.is_admin === true;
}

const CACHE_MS = 15_000;
let cache: { at: number; value: Promise<ForkConfig | null> } | null = null;

function normalize(raw: unknown): ForkConfig | null {
  const data = raw as Partial<ForkConfig> | null;
  if (!data || typeof data !== "object") return null;
  const guest = data.guest;
  return {
    wake: { rooms: { ...(data.wake?.rooms ?? {}) } },
    guest: {
      guest_rooms: [...(guest?.guest_rooms ?? [])],
      guest_schedules: { ...(guest?.guest_schedules ?? {}) },
      end_date: guest?.end_date ?? null,
    },
  };
}

/** The configuration, or `null` for a non-admin, a refusal or a stopped fork. */
export function loadForkConfig(hass: HomeAssistant, force = false): Promise<ForkConfig | null> {
  if (!isAdmin(hass)) return Promise.resolve(null);
  const now = Date.now();
  if (!force && cache && now - cache.at < CACHE_MS) return cache.value;
  const value = Promise.resolve()
    .then(() => hass.callWS<unknown>({ type: "roommind/fork/config/get" }))
    .then(normalize)
    .catch(() => null);
  cache = { at: now, value };
  return value;
}

export type SaveResult = { ok: true; config: ForkConfig } | { ok: false };

/** Writes one section; the cache is dropped so the next read sees it. */
export async function saveForkSection(
  hass: HomeAssistant,
  section: ForkSection,
  config: Record<string, unknown>,
): Promise<SaveResult> {
  if (!isAdmin(hass)) return { ok: false };
  try {
    await hass.callWS({ type: "roommind/fork/config/set", section, config });
  } catch {
    return { ok: false };
  }
  cache = null;
  const fresh = await loadForkConfig(hass, true);
  window.dispatchEvent(new CustomEvent(CONFIG_CHANGED));
  return fresh ? { ok: true, config: fresh } : { ok: false };
}

export function resetForkConfigCache(): void {
  cache = null;
}
