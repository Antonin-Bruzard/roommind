// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { HomeAssistant } from "../types";
import { localize, type TranslationKey } from "../utils/localize";
import { resetForkConfigCache, type ForkConfig } from "./config";
import "./index";
import { RsForkPills } from "./rs-fork-pills";
import { RsForkWakeCard } from "./rs-fork-wake-card";
import forkEn from "./locales/en.json";
import forkFr from "./locales/fr.json";
import forkDe from "./locales/de.json";
import forkEs from "./locales/es.json";
import forkIt from "./locales/it.json";
import forkPl from "./locales/pl.json";
import { RsForkGuestSettings } from "./rs-fork-guest-settings";
import { validateGuest, todayIso, toPayload } from "./guest-validate";
import { validateWakeRoom } from "./wake-validate";
import { earliestWake, wakeSensorId } from "./wake-state";
import { formatShortDate, formatWakeTime, ft } from "./i18n";

const NOW = new Date("2026-12-09T08:00:00Z");
const markup = "<img src=x onerror=alert(1)>";

const CONFIG: ForkConfig = {
  wake: {
    rooms: {
      piece_exemple: {
        persons: [
          {
            person_entity: "person.personne_a",
            sources: ["sensor.telephone_a", "sensor.montre_a"],
          },
          { person_entity: "person.personne_b", sources: ["sensor.telephone_b"] },
        ],
        window_start: "04:00:00",
        window_end: "11:00:00",
        min_comfort_minutes: 60,
      },
    },
  },
  guest: {
    guest_rooms: ["piece_invites"],
    guest_schedules: { piece_invites: "schedule.invites" },
    end_date: "2026-12-14",
  },
};

const EMPTY: ForkConfig = {
  wake: { rooms: {} },
  guest: { guest_rooms: [], guest_schedules: {}, end_date: null },
};

type Calls = { type: string; [k: string]: unknown }[];

function makeHass(opts: {
  admin: boolean;
  config?: ForkConfig | "refuse";
  states?: HomeAssistant["states"];
}) {
  const calls: Calls = [];
  const callWS = vi.fn(async (msg: { type: string }) => {
    calls.push(msg as Calls[number]);
    if (msg.type === "roommind/fork/config/get") {
      if (opts.config === "refuse" || !opts.config) throw { code: "unauthorized" };
      return structuredClone(opts.config);
    }
    if (msg.type === "roommind/rooms/list")
      return { rooms: { piece_exemple: {}, piece_invites: {} } };
    return null;
  });
  const callService = vi.fn(async () => undefined);
  const hass = {
    language: "en",
    user: { is_admin: opts.admin },
    config: { unit_system: { temperature: "°C" }, time_zone: "UTC" },
    areas: { piece_invites: { area_id: "piece_invites", name: "Chambre invités" } },
    entities: {},
    devices: {},
    states: opts.states ?? {},
    callWS,
    callService,
  } as unknown as HomeAssistant;
  return { hass, calls, callWS, callService };
}

const state = (s: string, attributes: Record<string, unknown> = {}) =>
  ({
    state: s,
    attributes,
    entity_id: "x",
    last_changed: "",
    last_updated: "",
    context: {},
  }) as never;

const baseStates = () => ({
  "person.personne_a": state("home", { friendly_name: "Personne A" }),
  "person.personne_b": state("not_home", { friendly_name: "Personne B" }),
  "sensor.telephone_a": state("2026-12-10T05:50:00+00:00"),
  "sensor.montre_a": state("2026-12-10T06:15:00+00:00"),
  "sensor.telephone_b": state("2026-12-10T05:00:00+00:00"),
  [wakeSensorId("person.personne_a")]: state("2026-12-10T05:50:00+00:00"),
  [wakeSensorId("person.personne_b")]: state("unknown"),
  "switch.roommind_guest_mode": state("on"),
});

async function mount<T extends HTMLElement & { updateComplete: Promise<boolean> }>(
  tag: string,
  props: Record<string, unknown>,
): Promise<T> {
  const el = document.createElement(tag) as T;
  Object.assign(el, props);
  document.body.append(el);
  await el.updateComplete;
  await vi.advanceTimersByTimeAsync(0);
  await el.updateComplete;
  return el;
}

const text = (el: HTMLElement) => el.shadowRoot!.textContent!.replace(/\s+/g, " ");

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
  resetForkConfigCache();
});

afterEach(() => {
  vi.useRealTimers();
  document.body.replaceChildren();
});

describe("pills", () => {
  test("admin sees the guest pill and the wake time, never a name", async () => {
    const { hass } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkPills>("rs-fork-pills", { hass, areaId: "piece_exemple" });
    expect(text(el)).toContain("Wake-up: comfort from 05:50");
    expect(text(el)).not.toContain("Personne A");
    expect(text(el)).not.toContain("Guest mode");
    const guest = await mount<RsForkPills>("rs-fork-pills", { hass, areaId: "piece_invites" });
    expect(text(guest)).toContain("Guest mode");
    expect(text(guest)).toContain("14");
    expect(text(guest)).not.toContain("Wake-up");
  });

  test("non-admin: end_date attribute shows the date; missing switch shows nothing", async () => {
    const states = baseStates();
    states["switch.roommind_guest_mode"] = state("on", {
      guest_rooms: ["piece_invites"],
      end_date: "2026-12-14",
    });
    const { hass, callWS } = makeHass({ admin: false, config: CONFIG, states });
    const pill = await mount<RsForkPills>("rs-fork-pills", { hass, areaId: "piece_invites" });
    expect(text(pill)).toContain("14");
    const none = baseStates();
    delete none["switch.roommind_guest_mode"];
    const bare = makeHass({ admin: false, config: CONFIG, states: none });
    const empty = await mount<RsForkPills>("rs-fork-pills", {
      hass: bare.hass,
      areaId: "piece_invites",
    });
    expect(empty.shadowRoot!.querySelector(".pill")).toBeNull();
    expect(callWS).not.toHaveBeenCalled();
  });

  test("non-admin: guest pill from the switch attributes, no wake, no fork call", async () => {
    const states = baseStates();
    states["switch.roommind_guest_mode"] = state("on", { guest_rooms: ["piece_invites"] });
    const { hass, callWS } = makeHass({ admin: false, config: CONFIG, states });
    const guest = await mount<RsForkPills>("rs-fork-pills", { hass, areaId: "piece_invites" });
    expect(text(guest)).toContain("Guest mode");
    const other = await mount<RsForkPills>("rs-fork-pills", { hass, areaId: "piece_exemple" });
    expect(other.shadowRoot!.querySelector(".pill")).toBeNull();
    expect(callWS).not.toHaveBeenCalled();
  });

  test("switch off: no pill; refused config: no crash", async () => {
    const states = baseStates();
    states["switch.roommind_guest_mode"] = state("off");
    const off = makeHass({ admin: true, config: CONFIG, states });
    const a = await mount<RsForkPills>("rs-fork-pills", {
      hass: off.hass,
      areaId: "piece_invites",
    });
    expect(a.shadowRoot!.querySelector(".pill")).toBeNull();
    resetForkConfigCache();
    const refused = makeHass({ admin: true, config: "refuse", states: baseStates() });
    const b = await mount<RsForkPills>("rs-fork-pills", {
      hass: refused.hass,
      areaId: "piece_exemple",
    });
    expect(b.shadowRoot!.querySelector(".pill")).toBeNull();
  });

  test("no end date: plain label; reloads on a config change", async () => {
    const cfg = structuredClone(CONFIG);
    cfg.guest.end_date = null;
    const { hass } = makeHass({ admin: true, config: cfg, states: baseStates() });
    const el = await mount<RsForkPills>("rs-fork-pills", { hass, areaId: "piece_invites" });
    expect(text(el)).toContain("Guest mode");
    expect(text(el)).not.toContain("until");
    window.dispatchEvent(new CustomEvent("roommind-fork-config-changed"));
    await vi.advanceTimersByTimeAsync(0);
    await el.updateComplete;
    expect(text(el)).toContain("Guest mode");
  });
});

describe("wake card", () => {
  test("non-admin: nothing rendered, no fork call", async () => {
    const { hass, callWS } = makeHass({ admin: false, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    expect(el.shadowRoot!.querySelector("ha-card")).toBeNull();
    expect(text(el)).not.toContain("Personne");
    expect(callWS).not.toHaveBeenCalled();
  });

  test("refused or stopped fork: nothing, no crash", async () => {
    const { hass } = makeHass({ admin: true, config: "refuse" });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    expect(el.shadowRoot!.querySelector("ha-card")).toBeNull();
  });

  test("admin without configuration: empty state", async () => {
    const { hass } = makeHass({ admin: true, config: EMPTY, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    const t = text(el);
    expect(
      el.shadowRoot!.querySelector<HTMLElement & { heading: string }>("rs-list-row")!.heading,
    ).toBe("Wake-up");
    expect(t).toContain("No one selected");
    expect(t).toContain("Add a person: comfort will start at their wake-up.");
    expect(el.shadowRoot!.querySelector(".person")).toBeNull();
  });

  test("admin with configuration: people, sources, retained wake-up", async () => {
    const { hass } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    const t = text(el);
    expect(t).toContain("Next wake-up used: 05:50 (Personne A)");
    expect(el.shadowRoot!.querySelectorAll(".person")).toHaveLength(2);
    expect(el.shadowRoot!.querySelectorAll("ha-entity-picker")).toHaveLength(3);
    expect(t).toContain("Next wake-up: 05:50");
    expect(t).toContain("ignored, person away");
    expect(t).toContain("Away · wake-up ignored");
    expect(t).toContain("Morning window");
    expect(
      el.shadowRoot!.querySelector<HTMLElement & { display: string }>("rs-stepper")!.display,
    ).toBe("60 min");
  });

  test("markup in names stays text (S17)", async () => {
    const states = baseStates();
    states["person.personne_a"] = state("home", { friendly_name: markup });
    const { hass } = makeHass({ admin: true, config: CONFIG, states });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    expect(el.shadowRoot!.querySelector("img")).toBeNull();
    expect(text(el)).toContain(markup);
  });

  test("an invalid edit shows the errors and writes nothing", async () => {
    const { hass, calls } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    el.shadowRoot!.querySelector<HTMLButtonElement>("button.text")!.click(); // add a source
    await el.updateComplete;
    const stepper = el.shadowRoot!.querySelector("rs-stepper")!;
    stepper.dispatchEvent(new CustomEvent("value-changed", { detail: { value: 5 } }));
    await el.updateComplete;
    const t = text(el);
    expect(t).toContain("Fix the fields in red.");
    expect(t).toContain("Nothing is saved while an error remains.");
    expect(t).toContain("Empty source");
    expect(t).not.toContain("Choose at least one wake-up source.");
    expect(t).toContain("Between 15 and 240 minutes.");
    await vi.advanceTimersByTimeAsync(5000);
    expect(calls.some((c) => c.type === "roommind/fork/config/set")).toBe(false);
  });

  test("window order error", async () => {
    const { hass, calls } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    const inputs = el.shadowRoot!.querySelectorAll<HTMLInputElement>("input[type=time]");
    inputs[1].value = "03:00";
    inputs[1].dispatchEvent(new Event("change"));
    await el.updateComplete;
    expect(text(el)).toContain("The end must be after the start.");
    await vi.advanceTimersByTimeAsync(5000);
    expect(calls.some((c) => c.type === "roommind/fork/config/set")).toBe(false);
  });

  test("a valid edit is saved on its own with the wake section only", async () => {
    const { hass, calls } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    el.shadowRoot!.querySelector("rs-stepper")!.dispatchEvent(
      new CustomEvent("value-changed", { detail: { value: 90 } }),
    );
    await vi.advanceTimersByTimeAsync(1000);
    const set = calls.find((c) => c.type === "roommind/fork/config/set")!;
    expect(set.section).toBe("wake");
    const rooms = (set.config as { rooms: Record<string, { min_comfort_minutes: number }> }).rooms;
    expect(rooms.piece_exemple.min_comfort_minutes).toBe(90);
    expect(Object.keys(set.config as object)).toEqual(["rooms"]);
  });

  test("turning the card off removes the room; a refused save is reported", async () => {
    const { hass, calls, callWS } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    el.shadowRoot!.querySelector("rs-list-row")!.dispatchEvent(
      new CustomEvent("toggle-changed", { detail: false }),
    );
    await vi.advanceTimersByTimeAsync(10);
    await el.updateComplete;
    // a confirmation comes first; cancelling keeps the configuration
    expect(calls.some((c) => c.type === "roommind/fork/config/set")).toBe(false);
    const dialog = el.shadowRoot!.querySelector("rs-confirm-dialog")!;
    dialog.dispatchEvent(new CustomEvent("cancel"));
    await el.updateComplete;
    expect(el.shadowRoot!.querySelector("rs-confirm-dialog")).toBeNull();
    expect(el.shadowRoot!.querySelector(".body")).not.toBeNull();
    el.shadowRoot!.querySelector("rs-list-row")!.dispatchEvent(
      new CustomEvent("toggle-changed", { detail: false }),
    );
    await el.updateComplete;
    el.shadowRoot!.querySelector("rs-confirm-dialog")!.dispatchEvent(new CustomEvent("confirm"));
    await vi.advanceTimersByTimeAsync(10);
    const set = calls.find((c) => c.type === "roommind/fork/config/set")!;
    expect((set.config as { rooms: object }).rooms).toEqual({});
    expect(el.shadowRoot!.querySelector(".body")).toBeNull();
    // saving fails: the banner says so
    callWS.mockImplementation(async (msg: { type: string }) => {
      if (msg.type === "roommind/fork/config/set") throw { code: "invalid_format" };
      return structuredClone(CONFIG);
    });
    el.shadowRoot!.querySelector("rs-list-row")!.dispatchEvent(
      new CustomEvent("toggle-changed", { detail: true }),
    );
    await vi.advanceTimersByTimeAsync(10);
    await el.updateComplete;
    expect(text(el)).toContain("could not be saved");
  });

  test("a refused delete keeps the card on and shows the error", async () => {
    const { hass, callWS } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    callWS.mockImplementation(async (msg: { type: string }) => {
      if (msg.type === "roommind/fork/config/set") throw { code: "invalid_format" };
      return structuredClone(CONFIG);
    });
    el.shadowRoot!.querySelector("rs-list-row")!.dispatchEvent(
      new CustomEvent("toggle-changed", { detail: false }),
    );
    await el.updateComplete;
    el.shadowRoot!.querySelector("rs-confirm-dialog")!.dispatchEvent(new CustomEvent("confirm"));
    await vi.advanceTimersByTimeAsync(10);
    await el.updateComplete;
    expect(el.shadowRoot!.querySelector(".body")).not.toBeNull();
    expect(text(el)).toContain("could not be saved");
    expect(
      (el.shadowRoot!.querySelector("rs-list-row") as unknown as { checked: boolean }).checked,
    ).toBe(true);
  });

  test("saved room whose sensors do not exist yet: neutral message, no misleading banner", async () => {
    const states = baseStates();
    delete (states as Record<string, unknown>)[wakeSensorId("person.personne_a")];
    delete (states as Record<string, unknown>)[wakeSensorId("person.personne_b")];
    const { hass } = makeHass({ admin: true, config: CONFIG, states });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    expect(text(el)).toContain("Saved, active in a few seconds.");
    expect(text(el)).not.toContain("No wake-up");
  });

  test("active banner shows the second line; source picker only offers timestamps and next_alarms", async () => {
    const { hass } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    expect(text(el)).toContain("The morning comfort slot starts at");
    const picker = el.shadowRoot!.querySelector("section.person ha-entity-picker") as unknown as {
      entityFilter: (e: unknown) => boolean;
    };
    expect(picker.entityFilter({ attributes: { device_class: "timestamp" } })).toBe(true);
    expect(picker.entityFilter({ attributes: { next_alarms: [] } })).toBe(true);
    expect(picker.entityFilter({ attributes: { device_class: "temperature" } })).toBe(false);
  });

  test("a person who left after the wake-up was retained is ignored by banner and pill", async () => {
    const states = baseStates();
    states["person.personne_a"] = state("not_home", { friendly_name: "Personne A" });
    const { hass } = makeHass({ admin: true, config: CONFIG, states });
    const card = await mount<RsForkWakeCard>("rs-fork-wake-card", {
      hass,
      roomId: "piece_exemple",
    });
    expect(text(card)).not.toContain("Next wake-up used");
    expect(text(card)).toContain("Away · wake-up ignored");
    const pills = await mount<RsForkPills>("rs-fork-pills", { hass, areaId: "piece_exemple" });
    expect(pills.shadowRoot!.querySelector(".pill.wake")).toBeNull();
    // the sensor itself keeps its value
    expect(
      (states as Record<string, { state: string }>)[wakeSensorId("person.personne_a")].state,
    ).toBe("2026-12-10T05:50:00+00:00");
  });

  test("a person in another zone is not present", async () => {
    const states = baseStates();
    states["person.personne_a"] = state("work", { friendly_name: "Personne A" });
    const { hass } = makeHass({ admin: true, config: CONFIG, states });
    const pills = await mount<RsForkPills>("rs-fork-pills", { hass, areaId: "piece_exemple" });
    expect(pills.shadowRoot!.querySelector(".pill.wake")).toBeNull();
  });

  test.each([["unknown"], ["unavailable"]])(
    "a person whose state is %s counts as present",
    async (value) => {
      const states = baseStates();
      states["person.personne_a"] = state(value, { friendly_name: "Personne A" });
      const { hass } = makeHass({ admin: true, config: CONFIG, states });
      const card = await mount<RsForkWakeCard>("rs-fork-wake-card", {
        hass,
        roomId: "piece_exemple",
      });
      expect(text(card)).toContain("Next wake-up used");
      const pills = await mount<RsForkPills>("rs-fork-pills", { hass, areaId: "piece_exemple" });
      expect(pills.shadowRoot!.querySelector(".pill.wake")).not.toBeNull();
    },
  );

  test("a person entity that does not exist counts as present", async () => {
    const states = baseStates();
    delete (states as Record<string, unknown>)["person.personne_a"];
    const { hass } = makeHass({ admin: true, config: CONFIG, states });
    const pills = await mount<RsForkPills>("rs-fork-pills", { hass, areaId: "piece_exemple" });
    expect(pills.shadowRoot!.querySelector(".pill.wake")).not.toBeNull();
  });

  test("source errors: 'at least one' only when none is set; an empty second source says so", async () => {
    const withSecondEmpty = structuredClone(CONFIG);
    withSecondEmpty.wake.rooms.piece_exemple.persons[0].sources = ["sensor.telephone_a", ""];
    const a = makeHass({ admin: true, config: withSecondEmpty, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", {
      hass: a.hass,
      roomId: "piece_exemple",
    });
    (el as unknown as { _dirty: boolean })._dirty = true;
    el.requestUpdate();
    await el.updateComplete;
    expect(text(el)).toContain("Empty source");
    expect(text(el)).not.toContain("Choose at least one wake-up source");
    resetForkConfigCache();
    const noneSet = structuredClone(CONFIG);
    noneSet.wake.rooms.piece_exemple.persons[0].sources = [""];
    const b = makeHass({ admin: true, config: noneSet, states: baseStates() });
    const el2 = await mount<RsForkWakeCard>("rs-fork-wake-card", {
      hass: b.hass,
      roomId: "piece_exemple",
    });
    (el2 as unknown as { _dirty: boolean })._dirty = true;
    el2.requestUpdate();
    await el2.updateComplete;
    expect(text(el2)).toContain("Choose at least one wake-up source");
  });

  test("the duration stepper stays within 15 to 240", async () => {
    const { hass } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    const stepper = el.shadowRoot!.querySelector("rs-stepper") as unknown as {
      min: number;
      max: number;
    };
    expect([stepper.min, stepper.max]).toEqual([15, 240]);
  });

  test("unavailable and missing sensors warn", async () => {
    const states = baseStates();
    states["sensor.telephone_a"] = state("unavailable");
    delete (states as Record<string, unknown>)["sensor.montre_a"];
    states[wakeSensorId("person.personne_a")] = state("unknown");
    const { hass } = makeHass({ admin: true, config: CONFIG, states });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    const t = text(el);
    expect(t).toContain("Sensor unavailable — this wake-up is ignored.");
    expect(t).toContain("Sensor not found — choose another.");
    expect(t).toContain("Personne A’s sensors are not responding.");
  });

  test("adding a person offers a picker, then an empty source to fill", async () => {
    const { hass } = makeHass({ admin: true, config: EMPTY, states: baseStates() });
    const el = await mount<RsForkWakeCard>("rs-fork-wake-card", { hass, roomId: "piece_exemple" });
    el.shadowRoot!.querySelector<HTMLButtonElement>("button.outline")!.click();
    await el.updateComplete;
    const picker = el.shadowRoot!.querySelector("ha-entity-picker")!;
    picker.dispatchEvent(
      new CustomEvent("value-changed", { detail: { value: "person.personne_a" } }),
    );
    await el.updateComplete;
    expect(el.shadowRoot!.querySelectorAll(".person")).toHaveLength(1);
    expect(text(el)).toContain("Choose at least one wake-up source.");
  });
});

describe("guest settings", () => {
  test("non-admin: nothing, no fork call", async () => {
    const { hass, callWS } = makeHass({ admin: false, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkGuestSettings>("rs-fork-guest-settings", { hass });
    expect(el.shadowRoot!.querySelector("ha-card")).toBeNull();
    expect(callWS).not.toHaveBeenCalled();
  });

  test("room picker only offers RoomMind rooms", async () => {
    const { hass } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    (hass as unknown as { areas: object }).areas = {
      piece_exemple: { area_id: "piece_exemple", name: "A" },
      piece_invites: { area_id: "piece_invites", name: "B" },
      jardin: { area_id: "jardin", name: "Jardin" },
    };
    const el = await mount<RsForkGuestSettings>("rs-fork-guest-settings", { hass });
    const excluded = (el as unknown as { _excludedAreas(): string[] })._excludedAreas();
    expect(excluded).toContain("jardin");
    expect(excluded).not.toContain("piece_exemple");
  });

  test("admin: switch, rooms, end date; switch calls the HA service", async () => {
    const states = baseStates();
    states["schedule.invites"] = state("on");
    const { hass, callService } = makeHass({ admin: true, config: CONFIG, states });
    const el = await mount<RsForkGuestSettings>("rs-fork-guest-settings", { hass });
    const t = text(el);
    expect(t).toContain("Guest rooms");
    expect(t).toContain("Chambre invités");
    expect(t).toContain("Active until");
    expect(t).toContain("End of stay");
    expect(t).toContain("These rooms ignore the household being away");
    el.shadowRoot!.querySelector("rs-list-row")!.dispatchEvent(
      new CustomEvent("toggle-changed", { detail: false }),
    );
    expect(callService).toHaveBeenCalledWith("switch", "turn_off", {
      entity_id: "switch.roommind_guest_mode",
    });
  });

  test("empty configuration shows the empty state; adding a room without schedule is an error", async () => {
    const { hass, calls } = makeHass({ admin: true, config: EMPTY, states: baseStates() });
    const el = await mount<RsForkGuestSettings>("rs-fork-guest-settings", { hass });
    expect(text(el)).toContain("No guest room");
    el.shadowRoot!.querySelector<HTMLButtonElement>("button.outline")!.click();
    await el.updateComplete;
    expect(text(el)).toContain("Choose a room.");
    expect(text(el)).toContain("Choose a guest schedule.");
    expect(text(el)).toContain("Guest mode stays off while an error remains.");
    await vi.advanceTimersByTimeAsync(3000);
    expect(calls.some((c) => c.type === "roommind/fork/config/set")).toBe(false);
  });

  test("a past end date is an error; a valid change is saved; clearing the date works", async () => {
    const states = baseStates();
    states["schedule.invites"] = state("on");
    const { hass, calls } = makeHass({ admin: true, config: CONFIG, states });
    const el = await mount<RsForkGuestSettings>("rs-fork-guest-settings", { hass });
    const input = el.shadowRoot!.querySelector<HTMLInputElement>("input[type=date]")!;
    input.value = "2026-12-01";
    input.dispatchEvent(new Event("change"));
    await el.updateComplete;
    expect(text(el)).toContain("The end date has already passed.");
    input.value = "2026-12-20";
    input.dispatchEvent(new Event("change"));
    await vi.advanceTimersByTimeAsync(1000);
    const set = calls.find((c) => c.type === "roommind/fork/config/set")!;
    expect(set.section).toBe("guest");
    expect((set.config as { end_date: string }).end_date).toBe("2026-12-20");
  });

  test("a missing guest schedule warns", async () => {
    const { hass } = makeHass({ admin: true, config: CONFIG, states: baseStates() });
    const el = await mount<RsForkGuestSettings>("rs-fork-guest-settings", { hass });
    expect(text(el)).toContain("A guest schedule is missing");
    expect(text(el)).toContain("Schedule not found — choose another.");
  });
});

describe("pure helpers", () => {
  test("wake validation", () => {
    const ok = CONFIG.wake.rooms.piece_exemple;
    expect(validateWakeRoom(ok).valid).toBe(true);
    expect(validateWakeRoom({ ...ok, min_comfort_minutes: 14 }).errors.minutes).toBe(true);
    expect(validateWakeRoom({ ...ok, min_comfort_minutes: 241 }).errors.minutes).toBe(true);
    expect(validateWakeRoom({ ...ok, min_comfort_minutes: 15 }).valid).toBe(true);
    expect(
      validateWakeRoom({ ...ok, window_start: "11:00", window_end: "11:00" }).errors.window,
    ).toBe(true);
    const dup = {
      ...ok,
      persons: [{ person_entity: "person.personne_a", sources: ["sensor.a", "sensor.a"] }],
    };
    expect(validateWakeRoom(dup).errors.sources[0][1]).toBe(true);
    const none = { ...ok, persons: [{ person_entity: "person.personne_a", sources: [] }] };
    expect(validateWakeRoom(none).valid).toBe(false);
  });

  test("guest validation and payload", () => {
    const today = "2026-12-09";
    expect(validateGuest([{ area_id: "a", schedule: "schedule.x" }], null, today).valid).toBe(true);
    expect(validateGuest([{ area_id: "a", schedule: "schedule.x" }], today, today).valid).toBe(
      true,
    );
    expect(
      validateGuest([{ area_id: "a", schedule: "schedule.x" }], "2026-12-08", today).errors.endPast,
    ).toBe(true);
    expect(
      validateGuest([{ area_id: "a", schedule: "" }], null, today).errors.rooms[0].schedule,
    ).toBe(true);
    const twice = validateGuest(
      [
        { area_id: "a", schedule: "schedule.x" },
        { area_id: "a", schedule: "schedule.y" },
      ],
      null,
      today,
    );
    expect(twice.errors.rooms[1].room).toBe(true);
    expect(toPayload([{ area_id: "a", schedule: "schedule.x" }], null)).toEqual({
      guest_rooms: ["a"],
      guest_schedules: { a: "schedule.x" },
      end_date: null,
    });
    expect(todayIso(new Date(2026, 0, 5))).toBe("2026-01-05");
  });

  test("earliest wake ignores unusable states", () => {
    const { hass } = makeHass({ admin: true, states: baseStates() });
    expect(earliestWake(hass, ["person.personne_a", "person.personne_b"])?.person).toBe(
      "person.personne_a",
    );
    expect(earliestWake(hass, ["person.personne_b"])).toBeNull();
    hass.states[wakeSensorId("person.personne_b")] = state("not a date");
    expect(earliestWake(hass, ["person.personne_b"])).toBeNull();
  });

  test("formatting", () => {
    expect(formatWakeTime("2026-12-10T05:50:00+00:00", "en", "UTC")).toBe("05:50");
    expect(formatWakeTime("nope", "en")).toBeNull();
    expect(formatWakeTime("2026-12-10T05:50:00+00:00", "en", "Not/AZone")).toBeNull();
    expect(formatShortDate("2026-12-14", "fr")).toContain("14");
    expect(formatShortDate("garbage", "fr")).toBeNull();
    expect(formatShortDate("2026-13-45", "fr")).toBeNull();
  });

  test("every locale has every fork key (English until translated)", () => {
    const keys = Object.keys(forkEn);
    expect(keys.length).toBeGreaterThan(60);
    for (const [lang, catalogue] of Object.entries({
      fr: forkFr,
      de: forkDe,
      es: forkEs,
      it: forkIt,
      pl: forkPl,
    })) {
      expect(Object.keys(catalogue).sort(), lang).toEqual([...keys].sort());
    }
    for (const lang of ["en", "fr", "de", "es", "it", "pl"]) {
      for (const key of keys) {
        const out = localize(key as TranslationKey, lang);
        expect(out, `${lang} ${key}`).not.toBe(key);
        expect(out.trim(), `${lang} ${key}`).not.toBe("");
      }
    }
    expect(ft("fork.wake.title", "fr")).toBe("Réveil");
    expect(ft("fork.hero.guest", "fr", { date: "14 déc." })).toBe("Mode invité · jusqu’au 14 déc.");
    expect(ft("fork.wake.title", "de")).toBe("Wake-up");
  });
});
