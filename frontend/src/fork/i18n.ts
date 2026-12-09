/**
 * Fork translations, merged into the panel's catalogues at load time (no upstream edit).
 * Keys are prefixed `fork.`; de, es, it and pl carry the English text until translated.
 */
import en from "../locales/en.json";
import de from "../locales/de.json";
import es from "../locales/es.json";
import fr from "../locales/fr.json";
import it from "../locales/it.json";
import pl from "../locales/pl.json";
import forkEn from "./locales/en.json";
import forkFr from "./locales/fr.json";
import forkDe from "./locales/de.json";
import forkEs from "./locales/es.json";
import forkIt from "./locales/it.json";
import forkPl from "./locales/pl.json";
import { localize, type TranslationKey } from "../utils/localize";

Object.assign(en, forkEn);
Object.assign(fr, forkFr);
// No translation yet for these: English text, shown instead of the bare key.
Object.assign(de, forkDe);
Object.assign(es, forkEs);
Object.assign(it, forkIt);
Object.assign(pl, forkPl);

export type ForkKey = keyof typeof forkEn;

export function ft(
  key: ForkKey,
  language: string,
  params?: Record<string, string | number>,
): string {
  return localize(key as unknown as TranslationKey, language || "en", params);
}

/** `HH:MM` of a stored time (`HH:MM:SS` or `HH:MM`). */
export function clock(value: string): string {
  return value.slice(0, 5);
}

/** Local time of an ISO timestamp as `HH:MM`, or `null` when unusable. */
export function formatWakeTime(iso: string, language: string, timeZone?: string): string | null {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  try {
    return new Intl.DateTimeFormat(language || "en", {
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
      timeZone,
    }).format(date);
  } catch {
    return null;
  }
}

/** `14 déc.` for an ISO date (`YYYY-MM-DD`), or `null`. */
export function formatShortDate(iso: string, language: string, withYear = false): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!m) return null;
  const date = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  if (Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== iso) return null;
  return new Intl.DateTimeFormat(language || "en", {
    day: "numeric",
    month: "short",
    year: withYear ? "numeric" : undefined,
    timeZone: "UTC",
  }).format(date);
}
