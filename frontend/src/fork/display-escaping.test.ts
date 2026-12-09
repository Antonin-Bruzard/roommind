// @vitest-environment happy-dom
import { afterEach, describe, expect, test } from "vitest";
import type { AnalyticsData, HomeAssistant, RoomConfig } from "../types";
import { buildChartOptions } from "../utils/chart-builder";
import { RsRoomHero } from "../components/room-detail/rs-room-hero";
import { RsAnalyticsChart } from "../components/analytics/rs-analytics-chart";
import { RoomMindRoomCard } from "../card/roommind-room-card";

afterEach(() => document.body.replaceChildren());

const payload = "<img src=x onerror=alert(1)>";

const hass = {
  language: "en",
  config: { unit_system: { temperature: "°C" }, time_zone: "Europe/Paris" },
} as unknown as HomeAssistant;

// happy-dom without matchMedia would make the chart component's constructor throw.
if (!("matchMedia" in window)) {
  (window as unknown as { matchMedia: () => MediaQueryList }).matchMedia = () =>
    ({
      matches: false,
      addEventListener() {},
      removeEventListener() {},
    }) as unknown as MediaQueryList;
}

const liveStub = {
  current_temp: 21,
  current_humidity: 50,
  target_temp: 21,
  heat_target: 21,
  cool_target: 24,
  mode: "idle",
  heating_power: 0,
  device_setpoint: null,
  override_active: false,
  override_type: null,
  override_heat: null,
  override_cool: null,
  override_until: null,
  override_suppressed: false,
  active_schedule_index: 0,
  window_open: false,
  confidence: null,
  mpc_active: false,
  presence_away: false,
  mold_risk_level: "ok",
  mold_surface_rh: null,
  mold_surface_temp: null,
  mold_prevention_active: false,
  mold_prevention_delta: 0,
  blind_position: null,
  cover_auto_paused: false,
  cover_forced_reason: "",
  active_cover_schedule_index: 0,
  active_heat_sources: null,
  learning_paused_reason: null,
  compressor_protection_active: false,
  compressor_protection_reason: null,
  compressor_protection_until: null,
  coil_dry_active: false,
  coil_dry_phase: null,
  coil_dry_until: null,
  coil_dry_entities: [],
  schedule_temp_warnings: [],
  recent_temps: [],
};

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

  test("a label stays literal text", async () => {
    const config = {
      area_id: "piece_exemple",
      thermostats: [],
      acs: [],
      devices: [{}],
      temperature_sensor: "sensor.exemple",
      humidity_sensor: "",
      window_sensors: [],
      window_open_delay: 0,
      window_close_delay: 0,
      climate_mode: "auto",
      schedules: [{ entity_id: "schedule.exemple" }],
      schedule_selector_entity: "",
      comfort_heat: 21,
      comfort_cool: 24,
      eco_heat: 17,
      eco_cool: 27,
      live: liveStub,
    } as unknown as RoomConfig;
    const hero = new RsRoomHero();
    hero.hass = {
      ...hass,
      states: { "schedule.exemple": { state: "on", attributes: { friendly_name: payload } } },
    } as unknown as HomeAssistant;
    hero.area = { area_id: "piece_exemple", name: "Piece" } as never;
    hero.config = config;
    document.body.append(hero);
    await hero.updateComplete;

    expect(images(hero.shadowRoot!)).toHaveLength(0);
    expect(hero.shadowRoot!.querySelector(".why")!.textContent).toContain(payload);
  });
});

describe("analytics panel titles", () => {
  test("a title stays literal text", async () => {
    const now = Math.floor(Date.now() / 1000);
    const data = {
      detail: [
        {
          ts: now,
          room_temp: 21,
          outdoor_temp: null,
          target_temp: 21,
          mode: "idle",
          predicted_temp: null,
          window_open: false,
          heating_power: null,
          solar_irradiance: null,
          price: 0.2,
          price_level: "normal",
        },
      ],
      history: [],
      forecast: [],
      price_unit: payload,
      model: {},
    } as unknown as AnalyticsData;
    const chart = new RsAnalyticsChart();
    chart.hass = hass;
    chart.data = data;
    chart.language = "en";
    chart.rangeStart = (now - 3600) * 1000;
    chart.rangeEnd = now * 1000;
    chart.chartAnchor = now * 1000;
    chart.showPrice = true;
    document.body.append(chart);
    await chart.updateComplete;

    expect(images(chart.shadowRoot!)).toHaveLength(0);
    const titles = [...chart.shadowRoot!.querySelectorAll(".panel-title")]
      .map((element) => element.textContent)
      .join("|");
    expect(titles).toContain(payload);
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
