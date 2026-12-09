import { expect, test } from "vitest";
import type { AnalyticsData } from "../types";
import { buildCsvString } from "./analytics-export";

const point = {
  ts: 1_700_000_000,
  room_temp: 20,
  outdoor_temp: 5,
  target_temp: 21,
  mode: "heating",
  predicted_temp: 21,
  window_open: false,
  heating_power: 1,
  solar_irradiance: 0,
  target_reason: "vacation",
};

const data = { detail: [point], history: [], model: {} } as unknown as AnalyticsData;

test("the downloaded analytics CSV carries no presence or vacation reason column", () => {
  const csv = buildCsvString(data);
  expect(csv).not.toBeNull();
  expect(csv).not.toContain("target_reason");
  expect(csv).not.toContain("vacation");
});
