// @vitest-environment happy-dom
// H12 wiring: the upstream surfaces a non-admin can reach show the guest pill and nothing of the wake-up.
import { afterEach, expect, test, vi } from "vitest";

vi.mock("../card/rooms-feed", () => ({
  setFeedHass: vi.fn(),
  subscribeRooms: (listener: (feed: unknown, error: string) => void) => {
    listener(
      {
        rooms: {
          piece_invites: {
            area_id: "piece_invites",
            display_name: "Chambre invités",
            devices: [{ entity_id: "climate.trv", type: "trv" }],
            climate_mode: "auto",
            climate_control_enabled: true,
            is_outdoor: false,
            comfort_heat: 21,
            comfort_cool: 24,
            eco_heat: 17,
            eco_cool: 27,
            schedules: [],
            live: {
              current_temp: 20,
              target_temp: 21,
              heat_target: 21,
              cool_target: 24,
              mode: "heating",
            },
          },
        },
        climate_control_active: true,
        server_time: 1_700_000_000,
      },
      "",
    );
    return () => {};
  },
  refreshRooms: vi.fn(() => Promise.resolve()),
}));

import type { HomeAssistant } from "../types";
import { RoomMindRoomCard } from "../card/roommind-room-card";
import type { RsRoomHero } from "../components/room-detail/rs-room-hero";
import type { RsRoomDetail } from "../components/rs-room-detail";
import "../components/room-detail/rs-room-hero";
import "../components/rs-room-detail";
import { resetForkConfigCache } from "./config";
import "./index";

afterEach(() => {
  document.body.replaceChildren();
  resetForkConfigCache();
});

function makeHass(isAdmin: boolean) {
  const callWS = vi.fn(async (msg: { type: string }) => {
    if (msg.type === "roommind/fork/config/get") {
      return {
        wake: {
          rooms: {
            piece_invites: {
              persons: [{ person_entity: "person.personne_a", sources: ["sensor.telephone_a"] }],
              window_start: "04:00:00",
              window_end: "11:00:00",
              min_comfort_minutes: 60,
            },
          },
          retained: {},
        },
        guest: { guest_rooms: ["piece_invites"], guest_schedules: {}, end_date: null },
      };
    }
    return { rooms: {} };
  });
  const hass = {
    language: "en",
    user: { is_admin: isAdmin },
    states: {
      "switch.roommind_guest_mode": {
        state: "on",
        attributes: { guest_rooms: ["piece_invites"], end_date: "2026-12-14" },
      },
      "person.personne_a": { state: "home", attributes: { friendly_name: "Personne A" } },
      "sensor.telephone_a": { state: "2026-12-10T05:50:00+00:00", attributes: {} },
      "sensor.roommind_wake_personne_a": { state: "2026-12-10T05:50:00+00:00", attributes: {} },
    },
    areas: { piece_invites: { area_id: "piece_invites", name: "Chambre invités" } },
    entities: {},
    devices: {},
    config: { unit_system: { temperature: "°C" }, time_zone: "UTC" },
    callWS,
    callService: vi.fn(),
  } as unknown as HomeAssistant;
  return { hass, callWS };
}

const NO_WAKE = ["Wake-up", "Personne A", "05:50", "5:50", "telephone_a", "personne_a"];

function allText(root: ShadowRoot | Element): string {
  const parts: string[] = [root.textContent ?? ""];
  for (const el of root.querySelectorAll("*")) {
    if (el.shadowRoot) parts.push(allText(el.shadowRoot));
  }
  return parts.join(" ");
}

function noForkCommand(callWS: ReturnType<typeof makeHass>["callWS"]) {
  return !callWS.mock.calls.some(([m]) =>
    String((m as { type: string }).type).startsWith("roommind/fork/"),
  );
}

function define(tag: string, ctor: CustomElementConstructor) {
  if (!customElements.get(tag)) customElements.define(tag, ctor);
}

test("room card, non-admin: guest pill, no wake-up, no fork command", async () => {
  define("roommind-room-card-h12", RoomMindRoomCard);
  const { hass, callWS } = makeHass(false);
  const card = document.createElement("roommind-room-card-h12") as RoomMindRoomCard;
  card.hass = hass;
  card.setConfig({ type: "custom:roommind-room-card", area: "piece_invites" });
  document.body.append(card);
  await card.updateComplete;
  const pills = card.shadowRoot!.querySelector("rs-fork-pills") as HTMLElement & {
    updateComplete: Promise<boolean>;
  };
  expect(pills).not.toBeNull();
  await pills.updateComplete;
  const text = allText(card.shadowRoot!);
  expect(text).toContain("Guest mode");
  for (const s of NO_WAKE) expect(text).not.toContain(s);
  expect(noForkCommand(callWS)).toBe(true);
});

test("room hero, non-admin: guest pill, no wake-up, no fork command", async () => {
  const { hass, callWS } = makeHass(false);
  const hero = document.createElement("rs-room-hero") as RsRoomHero;
  hero.hass = hass;
  hero.area = { area_id: "piece_invites", name: "Chambre invités" } as RsRoomHero["area"];
  document.body.append(hero);
  await hero.updateComplete;
  const pills = hero.shadowRoot!.querySelector("rs-fork-pills") as HTMLElement & {
    updateComplete: Promise<boolean>;
  };
  expect(pills).not.toBeNull();
  await pills.updateComplete;
  const text = allText(hero.shadowRoot!);
  expect(text).toContain("Guest mode");
  for (const s of NO_WAKE) expect(text).not.toContain(s);
  expect(noForkCommand(callWS)).toBe(true);
});

test("room detail, non-admin: no wake card content, no fork command", async () => {
  const { hass, callWS } = makeHass(false);
  const detail = document.createElement("rs-room-detail") as RsRoomDetail;
  detail.hass = hass;
  detail.area = { area_id: "piece_invites", name: "Chambre invités" } as RsRoomDetail["area"];
  document.body.append(detail);
  await detail.updateComplete;
  await new Promise((r) => setTimeout(r, 0));
  const text = allText(detail.shadowRoot!);
  for (const s of NO_WAKE) expect(text).not.toContain(s);
  expect(noForkCommand(callWS)).toBe(true);
});

test("room hero, admin (control): the same wiring does show the wake-up time", async () => {
  const { hass } = makeHass(true);
  const hero = document.createElement("rs-room-hero") as RsRoomHero;
  hero.hass = hass;
  hero.area = { area_id: "piece_invites", name: "Chambre invités" } as RsRoomHero["area"];
  document.body.append(hero);
  await hero.updateComplete;
  const pills = hero.shadowRoot!.querySelector("rs-fork-pills") as HTMLElement & {
    updateComplete: Promise<boolean>;
  };
  await pills.updateComplete;
  await new Promise((r) => setTimeout(r, 0));
  await pills.updateComplete;
  expect(allText(hero.shadowRoot!)).toContain("05:50");
});
