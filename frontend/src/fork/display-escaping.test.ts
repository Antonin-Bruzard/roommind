// @vitest-environment happy-dom
import { afterEach, describe, expect, test } from "vitest";
import type { HomeAssistant } from "../types";
import { buildChartOptions } from "../utils/chart-builder";
import { RsRoomHero } from "../components/room-detail/rs-room-hero";
import { RoomMindRoomCard } from "../card/roommind-room-card";

afterEach(() => document.body.replaceChildren());

const payload = "<img src=x onerror=alert(1)>";

const hass = {
  language: "en",
  config: { unit_system: { temperature: "°C" }, time_zone: "Europe/Paris" },
} as unknown as HomeAssistant;

/** Every image in the tree, crossing open shadow roots. */
function images(root: Element | ShadowRoot | DocumentFragment): HTMLImageElement[] {
  const found: HTMLImageElement[] = [];
  for (const element of root.querySelectorAll("*")) {
    if (element.tagName === "IMG") found.push(element as HTMLImageElement);
    const shadow = (element as HTMLElement).shadowRoot;
    if (shadow) found.push(...images(shadow));
  }
  return found;
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("analytics tooltip", () => {
  test("values stay literal text", () => {
    const now = Date.now();
    const options = buildChartOptions([], [], {
      hass,
      language: "en",
      chartAnchor: now,
      rangeStart: now - 3_600_000,
      rangeEnd: now,
      priceUnit: payload,
    });
    const formatter = (options.tooltip as { formatter: (p: unknown[]) => HTMLElement }).formatter;
    const element = formatter([
      { seriesName: payload, color: "rgb(128, 128, 128)", value: [now, 21], seriesId: "room_temp" },
      { seriesName: "price", color: "rgb(128, 128, 128)", value: [now, 0.42], seriesId: "price" },
    ]);

    document.body.append(element);
    expect(images(document.body)).toHaveLength(0);
    expect(element.textContent).toContain(payload);
    expect(element.textContent).toContain(`0.42\u00A0${payload}`);
  });
});

describe("room panel", () => {
  test("a room name stays literal text", async () => {
    const hero = new RsRoomHero();
    hero.hass = hass;
    hero.area = { area_id: "piece_exemple", name: payload } as never;
    document.body.append(hero);
    await hero.updateComplete;

    expect(images(hero.shadowRoot!)).toHaveLength(0);
    expect(hero.shadowRoot!.querySelector("h2")!.textContent).toBe(payload);
  });
});

describe("room card", () => {
  test("a display name and an area name stay literal text", async () => {
    const byConfig = "piece_config";
    const byArea = "piece_area";
    const feed = {
      rooms: {
        [byConfig]: {
          area_id: byConfig,
          display_name: payload,
          devices: [{}],
          live: { current_temp: 21, mode: "idle" },
        },
        [byArea]: {
          area_id: byArea,
          display_name: "",
          devices: [{}],
          live: { current_temp: 21, mode: "idle" },
        },
      },
      climate_control_active: true,
    };
    const cardHass = {
      ...hass,
      areas: {
        [byConfig]: { area_id: byConfig, name: byConfig },
        [byArea]: { area_id: byArea, name: payload },
      },
      user: { is_admin: false },
      callWS: async () => feed,
    } as unknown as HomeAssistant;

    const cards = [byConfig, byArea].map((area) => {
      // The element registers only after the host page is ready; register it directly here.
      if (!customElements.get("roommind-room-card")) {
        customElements.define("roommind-room-card", RoomMindRoomCard);
      }
      const card = document.createElement("roommind-room-card") as RoomMindRoomCard;
      card.hass = cardHass;
      card.setConfig({ type: "custom:roommind-room-card", area });
      return card;
    });
    document.body.append(...cards);
    await flush();
    for (const card of cards) await card.updateComplete;

    for (const card of cards) {
      expect(images(card.shadowRoot!)).toHaveLength(0);
      expect(card.shadowRoot!.textContent).toContain(payload);
    }
  });
});
