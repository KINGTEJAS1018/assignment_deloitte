import { describe, expect, it } from 'vitest';
import {
  formatDualTime,
  formatTimeInZone,
  getZoneOffsetMinutes,
  isDstTransitionDay,
  spansMidnight,
} from './dateTime';

describe('M3 custom dateTime helper', () => {
  it('detects a DST clock-change day (Europe/Zurich spring forward)', () => {
    const before = new Date('2026-03-28T12:00:00Z');
    const after = new Date('2026-03-29T12:00:00Z');
    expect(getZoneOffsetMinutes(before, 'Europe/Zurich')).toBe(60);
    expect(getZoneOffsetMinutes(after, 'Europe/Zurich')).toBe(120);
    expect(isDstTransitionDay(new Date('2026-03-29T00:00:00Z'), 'Europe/Zurich')).toBe(true);
    expect(isDstTransitionDay(new Date('2026-03-29T00:00:00Z'), 'Asia/Kolkata')).toBe(false);
  });

  it('detects a late-night event that ends after midnight', () => {
    expect(
      spansMidnight('2026-03-06T18:00:00Z', '2026-03-07T05:10:00Z', 'Asia/Kolkata')
    ).toBe(true);
    expect(
      spansMidnight('2026-03-06T09:00:00Z', '2026-03-06T10:00:00Z', 'Asia/Kolkata')
    ).toBe(false);
  });

  it('shows every Monday 9am correctly across two time zones', () => {
    // Before DST (UTC+1): 09:00 CET = 08:00 UTC = 13:30 IST
    const winter = '2026-03-02T08:00:00Z';
    expect(formatTimeInZone(winter, 'Europe/Zurich')).toBe('09:00');
    expect(formatTimeInZone(winter, 'Asia/Kolkata')).toBe('13:30');

    // After DST (UTC+2): 09:00 CEST = 07:00 UTC = 12:30 IST
    const summer = '2026-03-30T07:00:00Z';
    expect(formatTimeInZone(summer, 'Europe/Zurich')).toBe('09:00');
    expect(formatTimeInZone(summer, 'Asia/Kolkata')).toBe('12:30');

    const dual = formatDualTime(winter, '2026-03-02T09:00:00Z', 'Asia/Kolkata', 'Europe/Zurich');
    expect(dual).toContain('13:30');
    expect(dual).toContain('09:00');
  });
});
