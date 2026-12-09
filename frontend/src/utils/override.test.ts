import { expect, test } from "vitest";
import { OVERRIDE_PANEL_HOURS } from "./override";

test("the panel offers 24 h for the longest override and no permanent option", () => {
  expect(OVERRIDE_PANEL_HOURS).toContain(24);
  expect(Math.max(...OVERRIDE_PANEL_HOURS)).toBe(24);
  expect(OVERRIDE_PANEL_HOURS).not.toContain(0);
});
