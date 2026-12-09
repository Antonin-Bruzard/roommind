/** Reads of the fork's entities (`sensor.roommind_wake_<person>`, the guest switch). */
import type { HomeAssistant } from "../types";
import { GUEST_SWITCH } from "./config";

export function wakeSensorId(personEntity: string): string {
  return `sensor.roommind_wake_${personEntity.replace(/^person\./, "")}`;
}

export function personName(hass: HomeAssistant, entity: string): string {
  const name = hass.states?.[entity]?.attributes?.friendly_name;
  return typeof name === "string" && name ? name : entity;
}

/** ISO text of an entity state when it is a usable timestamp, else `null`. */
export function timestampState(hass: HomeAssistant, entity: string): string | null {
  const state = hass.states?.[entity]?.state;
  if (!state || state === "unknown" || state === "unavailable") return null;
  return Number.isNaN(new Date(state).getTime()) ? null : state;
}

export interface RetainedWake {
  time: string;
  person: string;
}

/**
 * Same rule as the server (A9): absent only when the state is `not_home` or a zone other than
 * `home`; `unknown`, `unavailable` or a missing entity count as present (comfort fallback).
 */
export function isHome(hass: HomeAssistant, entity: string): boolean {
  const state = hass.states?.[entity]?.state;
  if (state === undefined || state === "unknown" || state === "unavailable") return true;
  return state === "home";
}

/** The earliest retained wake-up among the given people who are present (A10). */
export function earliestWake(hass: HomeAssistant, persons: string[]): RetainedWake | null {
  let best: RetainedWake | null = null;
  for (const person of persons) {
    if (!isHome(hass, person)) continue;
    const time = timestampState(hass, wakeSensorId(person));
    if (time && (!best || new Date(time) < new Date(best.time))) best = { time, person };
  }
  return best;
}

export function guestModeOn(hass: HomeAssistant): boolean {
  return hass.states?.[GUEST_SWITCH]?.state === "on";
}

/** Optional switch attributes every user can read: guest rooms and the end date. */
export function guestSwitchAttributes(hass: HomeAssistant): {
  rooms: string[] | null;
  endDate: string | null;
} {
  const attrs = hass.states?.[GUEST_SWITCH]?.attributes ?? {};
  const rooms = Array.isArray(attrs.guest_rooms)
    ? attrs.guest_rooms.filter((r): r is string => typeof r === "string")
    : null;
  const end = typeof attrs.end_date === "string" ? attrs.end_date : null;
  return { rooms, endDate: end };
}

/** Entities worth offering as a wake-up source: timestamps, or sensors with `next_alarms`. */
export function isWakeSource(entity: {
  entity_id?: string;
  attributes?: Record<string, unknown>;
}): boolean {
  const attrs = entity.attributes ?? {};
  return attrs.device_class === "timestamp" || attrs.next_alarms !== undefined;
}
