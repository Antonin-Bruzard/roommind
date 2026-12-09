// @vitest-environment happy-dom
// fork-hook: H11
import { afterEach, describe, expect, test } from "vitest";
import type { HassArea, HomeAssistant } from "../../types";
import { RsRoomHero } from "./rs-room-hero";

afterEach(() => document.body.replaceChildren());

const payload = "<img src=x onerror=alert(1)>";

const hass = {
  language: "en",
  config: { unit_system: { temperature: "°C" } },
} as unknown as HomeAssistant;

describe("room panel keeps Home Assistant names literal", () => {
  test("a room name carrying markup stays text", async () => {
    const hero = new RsRoomHero();
    hero.hass = hass;
    hero.area = { area_id: "piece_exemple", name: payload } as HassArea;
    document.body.append(hero);
    await hero.updateComplete;

    expect(hero.shadowRoot!.querySelectorAll("img")).toHaveLength(0);
    expect(hero.shadowRoot!.querySelector("h2")!.textContent).toBe(payload);
  });
});
