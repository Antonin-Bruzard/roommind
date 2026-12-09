/** Client-side checks of the guest section; the server repeats them (S2). */

export interface GuestRoomDraft {
  area_id: string;
  schedule: string;
}

export interface GuestErrors {
  rooms: Record<number, { room?: true; schedule?: true }>;
  endPast: boolean;
}

/** Local calendar date as `YYYY-MM-DD`. */
export function todayIso(now: Date = new Date()): string {
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${m}-${d}`;
}

export function validateGuest(
  rooms: GuestRoomDraft[],
  endDate: string | null,
  today: string = todayIso(),
): { valid: boolean; errors: GuestErrors } {
  const errors: GuestErrors = { rooms: {}, endPast: false };
  const seen = new Set<string>();
  rooms.forEach((room, i) => {
    if (!room.area_id || seen.has(room.area_id)) (errors.rooms[i] ??= {}).room = true;
    seen.add(room.area_id);
    if (!room.schedule.startsWith("schedule.")) (errors.rooms[i] ??= {}).schedule = true;
  });
  errors.endPast = endDate !== null && endDate < today;
  return { valid: Object.keys(errors.rooms).length === 0 && !errors.endPast, errors };
}

export function toPayload(rooms: GuestRoomDraft[], endDate: string | null) {
  return {
    guest_rooms: rooms.map((r) => r.area_id),
    guest_schedules: Object.fromEntries(rooms.map((r) => [r.area_id, r.schedule])),
    end_date: endDate,
  };
}
