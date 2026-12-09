// @vitest-environment happy-dom
import { afterEach, expect, test, vi } from "vitest";

const state = vi.hoisted(() => ({
  feed: {
    rooms: {
      living: {
        area_id: "living",
        display_name: "Living",
        devices: [{ entity_id: "climate.trv", type: "trv" }],
        climate_mode: "auto",
        climate_control_enabled: true,
        is_outdoor: false,
        comfort_heat: 21,
        comfort_cool: 24,
        eco_heat: 17,
        eco_cool: 27,
        schedules: [{ entity_id: "schedule.living" }],
        live: {
          current_temp: 20.5,
          target_temp: 21,
          heat_target: 21,
          cool_target: 24,
          mode: "heating",
          override_active: false,
        },
      },
    },
    climate_control_active: true,
    server_time: 1_700_000_000,
  },
}));

vi.mock("./rooms-feed", () => ({
  setFeedHass: vi.fn(),
  subscribeRooms: (listener: (feed: unknown, error: string) => void) => {
    listener(state.feed, "");
    return () => {};
  },
  refreshRooms: vi.fn(() => Promise.resolve()),
}));

import type { HomeAssistant } from "../types";
import { RoomMindRoomCard } from "./roommind-room-card";

afterEach(() => document.body.replaceChildren());

function hass(isAdmin: boolean): HomeAssistant {
  return {
    language: "en",
    user: { is_admin: isAdmin },
    states: {},
    areas: { living: { name: "Living" } },
    entities: {},
    config: { unit_system: { temperature: "°C" } },
    callWS: vi.fn(),
  } as unknown as HomeAssistant;
}

const TAG = "roommind-room-card-test";
if (!customElements.get(TAG)) customElements.define(TAG, RoomMindRoomCard);

async function renderCard(isAdmin: boolean) {
  const card = document.createElement(TAG) as RoomMindRoomCard;
  card.hass = hass(isAdmin);
  card.setConfig({ type: "custom:roommind-room-card", area: "living" });
  document.body.append(card);
  await card.updateComplete;
  return card;
}

test("a non-admin pilots a configured room from the reduced view", async () => {
  const card = await renderCard(false);
  const root = card.shadowRoot!;
  // Mode buttons and the control switch are still offered.
  expect(root.querySelectorAll(".segment").length).toBeGreaterThan(0);
  // Comfort/eco targets are read-only: the steppers have no +/- buttons.
  const temps = root.querySelector(".temps-section")!;
  expect(temps.querySelectorAll(".step").length).toBe(0);
  expect(temps.querySelector(".value")).not.toBeNull();
});

test("an admin keeps the editable comfort and eco steppers", async () => {
  const card = await renderCard(true);
  const temps = card.shadowRoot!.querySelector(".temps-section")!;
  expect(temps.querySelectorAll(".step").length).toBeGreaterThan(0);
});

test("a non-admin's quick choices send the expected override messages", async () => {
  const card = await renderCard(false);
  const ws = card.hass.callWS as unknown as {
    mock: { calls: [{ type: string; override_type?: string; heat?: number; cool?: number }][] };
  };
  const click = async (selector: string) => {
    const el = card.shadowRoot!.querySelector(selector) as HTMLElement | null;
    expect(el).not.toBeNull();
    el!.click();
    await card.updateComplete;
    await Promise.resolve();
  };

  await click(".segment.comfort");
  await click(".segment.eco");
  await click(".segment.schedule");
  await click(".segment.custom");
  await click(".duration .chip");

  const messages = ws.mock.calls.map(([message]) => message);
  const types = messages.map((message) => message.type);
  expect(types).toContain("roommind/override/clear");
  const sets = messages.filter((message) => message.type === "roommind/override/set");
  expect(sets.some((message) => message.override_type === "boost")).toBe(true);
  expect(sets.some((message) => message.override_type === "eco")).toBe(true);
  expect(
    sets.some(
      (message) =>
        message.override_type === "custom" && message.heat != null && message.cool != null,
    ),
  ).toBe(true);
});
