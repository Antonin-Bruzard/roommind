/** Client-side checks of the wake section; the server repeats them (S2). */
import type { ForkWakeRoom } from "./config";

export const MIN_COMFORT_MIN = 15;
export const MIN_COMFORT_MAX = 240;
export const MAX_PERSONS = 20;
export const MAX_SOURCES = 10;

export interface WakeErrors {
  /** Per person index, per source index: the source is empty or a duplicate. */
  sources: Record<number, Record<number, true>>;
  window: boolean;
  minutes: boolean;
}

function minutesOfDay(value: string): number | null {
  const m = /^(\d{2}):(\d{2})/.exec(value);
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}

export function validateWakeRoom(room: ForkWakeRoom): { valid: boolean; errors: WakeErrors } {
  const errors: WakeErrors = { sources: {}, window: false, minutes: false };
  room.persons.forEach((person, p) => {
    const seen = new Set<string>();
    person.sources.forEach((source, s) => {
      if (!source || !source.startsWith("sensor.") || seen.has(source)) {
        (errors.sources[p] ??= {})[s] = true;
      }
      seen.add(source);
    });
    if (person.sources.length === 0) (errors.sources[p] ??= {})[0] = true;
  });
  const start = minutesOfDay(room.window_start);
  const end = minutesOfDay(room.window_end);
  errors.window = start === null || end === null || start >= end;
  const mins = room.min_comfort_minutes;
  errors.minutes = !Number.isInteger(mins) || mins < MIN_COMFORT_MIN || mins > MIN_COMFORT_MAX;
  const valid = Object.keys(errors.sources).length === 0 && !errors.window && !errors.minutes;
  return { valid, errors };
}
