/**
 * Shared custom date-time & timezone helper (uses native Date + Intl.DateTimeFormat only).
 * Required by M3 rules: no date-fns, moment, Luxon, or rrule libraries.
 */

export function getUserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch {
    return 'UTC';
  }
}

export function formatTimeInZone(iso: string, timeZone: string): string {
  const dt = new Date(iso);
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(dt);
}

export function formatShortDateInZone(iso: string, timeZone: string): string {
  const dt = new Date(iso);
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
  }).format(dt);
}

export function getDateKeyInZone(iso: string, timeZone: string): string {
  const dt = new Date(iso);
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(dt);
  const y = parts.find((p) => p.type === 'year')?.value ?? '1970';
  const m = parts.find((p) => p.type === 'month')?.value ?? '01';
  const d = parts.find((p) => p.type === 'day')?.value ?? '01';
  return `${y}-${m}-${d}`;
}

export function getZoneOffsetMinutes(dt: Date, timeZone: string): number {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone,
    timeZoneName: 'shortOffset',
  }).formatToParts(dt);
  const raw = parts.find((p) => p.type === 'timeZoneName')?.value ?? 'GMT';
  const match = raw.match(/GMT([+-])(\d{1,2})(?::(\d{2}))?/);
  if (!match) return 0;
  const sign = match[1] === '-' ? -1 : 1;
  return sign * (Number(match[2]) * 60 + Number(match[3] ?? 0));
}

export function spansMidnight(startIso: string, endIso: string, timeZone: string): boolean {
  return getDateKeyInZone(startIso, timeZone) !== getDateKeyInZone(endIso, timeZone);
}

export function isDstTransitionDay(date: Date, timeZone: string): boolean {
  const start = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate(), 0, 0, 0));
  const end = new Date(start.getTime() + 24 * 60 * 60 * 1000);
  return getZoneOffsetMinutes(start, timeZone) !== getZoneOffsetMinutes(end, timeZone);
}

export function formatDualTime(startIso: string, endIso: string, userTz: string, eventTz: string): string {
  const local = `${formatTimeInZone(startIso, userTz)}–${formatTimeInZone(endIso, userTz)} ${shortZoneLabel(startIso, userTz)}`;
  if (eventTz === userTz) return local;
  const own = `${formatTimeInZone(startIso, eventTz)} ${shortZoneLabel(startIso, eventTz)}`;
  return `${local} · ${own}`;
}

export function shortZoneLabel(iso: string, timeZone: string): string {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone,
    timeZoneName: 'short',
  }).formatToParts(new Date(iso));
  return parts.find((p) => p.type === 'timeZoneName')?.value ?? timeZone;
}

export function getStartOfWeek(anchor: Date, weekStartsOn: 0 | 1 = 1): Date {
  const d = new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate());
  const diff = (d.getDay() - weekStartsOn + 7) % 7;
  d.setDate(d.getDate() - diff);
  return d;
}

export function addDays(date: Date, days: number): Date {
  const d = new Date(date.getTime());
  d.setDate(d.getDate() + days);
  return d;
}

export function getMonthGridDays(anchor: Date, weekStartsOn: 0 | 1 = 1): Date[] {
  const firstOfMonth = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
  const start = getStartOfWeek(firstOfMonth, weekStartsOn);
  return Array.from({ length: 42 }, (_, i) => addDays(start, i));
}

export function detectClashes<T extends { event_id: string; start_at: string; end_at: string }>(
  items: T[]
): Set<string> {
  const clashed = new Set<string>();
  for (let i = 0; i < items.length; i++) {
    const aStart = Date.parse(items[i].start_at);
    const aEnd = Date.parse(items[i].end_at);
    for (let j = i + 1; j < items.length; j++) {
      const bStart = Date.parse(items[j].start_at);
      const bEnd = Date.parse(items[j].end_at);
      if (aStart < bEnd && bStart < aEnd) {
        clashed.add(`${items[i].event_id}:${items[i].start_at}`);
        clashed.add(`${items[j].event_id}:${items[j].start_at}`);
      }
    }
  }
  return clashed;
}
