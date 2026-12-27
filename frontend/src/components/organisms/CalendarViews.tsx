import type { CalendarOccurrence } from '../../api/types';
import {
  addDays,
  detectClashes,
  formatDualTime,
  formatShortDateInZone,
  getDateKeyInZone,
  getMonthGridDays,
  getStartOfWeek,
  isDstTransitionDay,
  spansMidnight,
} from '../../utils/dateTime';
import { Badge } from '../atoms';
import styles from './CalendarViews.module.scss';

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

function groupByDate(events: CalendarOccurrence[], userTz: string): Map<string, CalendarOccurrence[]> {
  const map = new Map<string, CalendarOccurrence[]>();
  for (const ev of events) {
    const startKey = getDateKeyInZone(ev.start_at, userTz);
    const list = map.get(startKey) ?? [];
    list.push(ev);
    map.set(startKey, list);
    // Also show overnight events on the next day
    if (spansMidnight(ev.start_at, ev.end_at, userTz)) {
      const endKey = getDateKeyInZone(ev.end_at, userTz);
      const nextList = map.get(endKey) ?? [];
      nextList.push(ev);
      map.set(endKey, nextList);
    }
  }
  return map;
}

export function CalendarViews({
  mode,
  anchor,
  userTz,
  events,
  onSelectEvent,
}: {
  mode: 'day' | 'week' | 'month';
  anchor: Date;
  userTz: string;
  events: CalendarOccurrence[];
  onSelectEvent: (ev: CalendarOccurrence) => void;
}) {
  const clashes = detectClashes(events);
  const byDate = groupByDate(events, userTz);
  const todayKey = getDateKeyInZone(new Date().toISOString(), userTz);

  if (mode === 'day') {
    const key = getDateKeyInZone(anchor.toISOString(), userTz);
    const dayEvents = byDate.get(key) ?? [];
    return (
      <div className={styles.dayList}>
        {dayEvents.length === 0 ? (
          <p style={{ color: 'var(--text-2)', margin: 0 }}>
            No events on {formatShortDateInZone(anchor.toISOString(), userTz)}.
          </p>
        ) : (
          dayEvents.map((ev) => {
            const isClash = clashes.has(`${ev.event_id}:${ev.start_at}`);
            const overnight = spansMidnight(ev.start_at, ev.end_at, userTz);
            return (
              <button
                key={ev.occurrence_key}
                type="button"
                className={styles.dayRow}
                onClick={() => onSelectEvent(ev)}
              >
                <div>
                  <strong>{ev.title}</strong>
                  <div style={{ fontSize: 12.5, color: 'var(--text-2)' }}>
                    {formatDualTime(ev.start_at, ev.end_at, userTz, ev.timezone)}
                  </div>
                </div>
                <div style={{ display: 'flex', gap: 6 }}>
                  {overnight && <Badge tone="warn">Ends next day</Badge>}
                  {ev.is_recurring && <Badge tone="neutral">Repeats</Badge>}
                  {isClash && <Badge tone="err">Clash</Badge>}
                </div>
              </button>
            );
          })
        )}
      </div>
    );
  }

  const days =
    mode === 'week'
      ? Array.from({ length: 7 }, (_, i) => addDays(getStartOfWeek(anchor, 1), i))
      : getMonthGridDays(anchor, 1);

  return (
    <div className={styles.grid7}>
      {WEEKDAYS.map((w) => (
        <div key={w} className={styles.dayHeader}>
          {w}
        </div>
      ))}
      {days.map((d) => {
        const key = getDateKeyInZone(d.toISOString(), userTz);
        const list = byDate.get(key) ?? [];
        const isCurrentMonth = d.getMonth() === anchor.getMonth();
        const isToday = key === todayKey;
        const dstChange = isDstTransitionDay(d, 'Europe/Zurich') || isDstTransitionDay(d, userTz);
        return (
          <div
            key={key}
            className={`${styles.cell} ${mode === 'month' && !isCurrentMonth ? styles.cellMuted : ''}`}
          >
            <div className={styles.cellTop}>
              <span className={isToday ? styles.todayDot : ''}>{d.getDate()}</span>
              {dstChange && <span className={styles.dstTag}>Clocks change</span>}
            </div>
            {list.map((ev) => {
              const isClash = clashes.has(`${ev.event_id}:${ev.start_at}`);
              const overnight = spansMidnight(ev.start_at, ev.end_at, userTz);
              return (
                <button
                  key={`${key}-${ev.occurrence_key}`}
                  type="button"
                  onClick={() => onSelectEvent(ev)}
                  className={`${styles.eventChip} ${isClash ? styles.clashChip : overnight ? styles.overnightChip : ''}`}
                  title={`${ev.title} (${formatDualTime(ev.start_at, ev.end_at, userTz, ev.timezone)})`}
                >
                  {overnight ? '✈ ' : ev.is_recurring ? '↻ ' : ''}
                  {ev.title}
                </button>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}
