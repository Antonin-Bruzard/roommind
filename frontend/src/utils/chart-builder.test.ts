// @vitest-environment happy-dom
// fork-hook: H11
import { afterEach, describe, expect, test } from "vitest";
import type { HomeAssistant } from "../types";
import { buildChartOptions } from "./chart-builder";

afterEach(() => document.body.replaceChildren());

const payload = "<img src=x onerror=alert(1)>";

const hass = {
  language: "en",
  config: { unit_system: { temperature: "°C" }, time_zone: "Europe/Paris" },
} as unknown as HomeAssistant;

function tooltipFormatter() {
  const now = Date.now();
  const options = buildChartOptions([], [], {
    hass,
    language: "en",
    chartAnchor: now,
    rangeStart: now - 3_600_000,
    rangeEnd: now,
    priceUnit: payload,
  });
  return {
    formatter: (options.tooltip as { formatter: (p: unknown[]) => HTMLElement }).formatter,
    now,
  };
}

describe("analytics tooltip keeps Home Assistant values literal", () => {
  test("a unit, an entity name and a series colour carrying markup stay text", () => {
    const { formatter, now } = tooltipFormatter();
    const element = formatter([
      { seriesName: payload, color: payload, value: [now, 21], seriesId: "room_temp" },
      { seriesName: "price", color: "rgb(128, 128, 128)", value: [now, 0.42], seriesId: "price" },
    ]);

    document.body.append(element);
    expect(document.querySelectorAll("img")).toHaveLength(0);
    // Rendered as text: the name and the unit (a sensor's unit_of_measurement attribute).
    expect(element.textContent).toContain(payload);
    expect(element.textContent).toContain(`price: 0.42\u00A0${payload}`);
  });
});
