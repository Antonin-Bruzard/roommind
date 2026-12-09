// @vitest-environment happy-dom
// The panel bundle and the card bundle each carry the fork's elements and are loaded in the same page.
import { expect, test, vi } from "vitest";

test("loading the card entry and the panel's fork entry in one page does not throw", async () => {
  await import("../card");
  await import("./index");
  for (const tag of ["rs-fork-pills", "rs-fork-wake-card", "rs-fork-guest-settings"]) {
    expect(customElements.get(tag), tag).toBeDefined();
  }
});

test("a second definition of a fork element keeps the first one", async () => {
  const first = customElements.get("rs-fork-pills");
  vi.resetModules();
  await import("./rs-fork-pills");
  expect(customElements.get("rs-fork-pills")).toBe(first);
});
