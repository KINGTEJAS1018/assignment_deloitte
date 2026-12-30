import { useState } from 'react';
import {
  createIdempotencyKey,
  useCreateEventMutation,
  useDeleteEventMutation,
  useListEventsQuery,
  useUpdateEventMutation,
} from '../api/lumiApi';
import type { CalendarOccurrence, FriendlyApiError } from '../api/types';
import { Badge, Button } from '../components/atoms';
import { FilterChips, ListStateView } from '../components/molecules';
import { CalendarViews, EventEditorModal, type EventDraftPayload } from '../components/organisms';
import { addDays, formatDualTime, getUserTimeZone } from '../utils/dateTime';

export function CalendarPage() {
  const userTz = getUserTimeZone();
  const [mode, setMode] = useState<'day' | 'week' | 'month'>('week');
  const [anchor, setAnchor] = useState<Date>(() => new Date());
  const [modalOpen, setModalOpen] = useState(false);
  const [selectedEvent, setSelectedEvent] = useState<CalendarOccurrence | null>(null);
  const [clashHints, setClashHints] = useState<string[]>([]);

  const rangeStart = addDays(anchor, -45).toISOString();
  const rangeEnd = addDays(anchor, 45).toISOString();
  const { data: events = [], isLoading, isError, error, refetch } = useListEventsQuery({
    start: rangeStart,
    end: rangeEnd,
  });
  const [createEvent] = useCreateEventMutation();
  const [updateEvent] = useUpdateEventMutation();
  const [deleteEvent] = useDeleteEventMutation();

  const apiErr = error as FriendlyApiError | undefined;
  const heading = new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric' }).format(anchor);

  async function handleSave(payload: EventDraftPayload) {
    if (selectedEvent) {
      const res = await updateEvent({
        id: selectedEvent.event_id,
        expected_version: selectedEvent.version ?? 1,
        title: payload.title,
        description: payload.description,
        timezone: payload.timezone,
        start_at: payload.start_at,
        end_at: payload.end_at,
        recurrence: payload.recurrence,
        edit_scope: payload.edit_scope ?? (selectedEvent.is_recurring ? 'occurrence' : 'series'),
        occurrence_key: selectedEvent.occurrence_key,
      }).unwrap();
      setClashHints(res.clash_hints ?? []);
    } else {
      const res = await createEvent({
        title: payload.title,
        description: payload.description,
        timezone: payload.timezone,
        start_at: payload.start_at,
        end_at: payload.end_at,
        recurrence: payload.recurrence,
        idempotencyKey: createIdempotencyKey(),
      }).unwrap();
      setClashHints(res.clash_hints ?? []);
    }
    setModalOpen(false);
    setSelectedEvent(null);
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 260px', gap: 16, alignItems: 'start' }}>
      <section className="lumi-card" style={{ overflow: 'hidden' }}>
        <div style={{ padding: '14px 16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Calendar</h2>
            <span style={{ fontSize: 12.5, color: 'var(--text-2)' }}>{heading}</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <Badge tone="neutral">Shown in {userTz}</Badge>
            <FilterChips
              options={[
                { value: 'day', label: 'Day' },
                { value: 'week', label: 'Week' },
                { value: 'month', label: 'Month' },
              ]}
              activeValue={mode}
              onChange={(v) => setMode(v as typeof mode)}
            />
            <Button size="sm" onClick={() => setAnchor(addDays(anchor, mode === 'day' ? -1 : mode === 'week' ? -7 : -30))}>
              ‹
            </Button>
            <Button size="sm" onClick={() => setAnchor(new Date())}>Today</Button>
            <Button size="sm" onClick={() => setAnchor(addDays(anchor, mode === 'day' ? 1 : mode === 'week' ? 7 : 30))}>
              ›
            </Button>
            <Button
              variant="primary"
              onClick={() => {
                setSelectedEvent(null);
                setClashHints([]);
                setModalOpen(true);
              }}
            >
              + New event
            </Button>
          </div>
        </div>

        {isLoading ? (
          <ListStateView kind="loading" />
        ) : isError ? (
          <ListStateView
            kind={apiErr?.kind === 'unreachable' ? 'offline' : 'error'}
            actionLabel="Try again"
            onAction={() => refetch()}
          />
        ) : (
          <CalendarViews
            mode={mode}
            anchor={anchor}
            userTz={userTz}
            events={events}
            onSelectEvent={(ev) => {
              setSelectedEvent(ev);
              setClashHints([]);
              setModalOpen(true);
            }}
          />
        )}
      </section>

      <aside className="lumi-card" style={{ padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: 10 }}>
        <h3 style={{ margin: 0, fontSize: 13.5 }}>Time zones & legend</h3>
        {selectedEvent ? (
          <div style={{ fontSize: 12.5, color: 'var(--text-2)' }}>
            <strong style={{ color: 'var(--text)' }}>{selectedEvent.title}</strong>
            <p style={{ margin: '6px 0' }}>
              {formatDualTime(selectedEvent.start_at, selectedEvent.end_at, userTz, selectedEvent.timezone)}
            </p>
            {selectedEvent.timezone !== userTz && (
              <div style={{ padding: 8, borderRadius: 6, background: 'var(--info-bg)', color: 'var(--info-text)', fontSize: 12 }}>
                Event is in <strong>{selectedEvent.timezone}</strong>. If clocks change there, your local time shifts automatically.
              </div>
            )}
          </div>
        ) : (
          <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-2)' }}>
            Click any event to inspect dual time zones, edit repeating rules, or see clashes.
          </p>
        )}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, paddingTop: 8, borderTop: '1px solid var(--border)' }}>
          <Badge tone="ok">Event</Badge>
          <Badge tone="warn">Overnight / DST</Badge>
          <Badge tone="err">Clash</Badge>
        </div>
      </aside>

      <EventEditorModal
        open={modalOpen}
        event={selectedEvent}
        clashHints={clashHints}
        onSave={handleSave}
        onDelete={async (eventId) => {
          await deleteEvent(eventId);
          setModalOpen(false);
          setSelectedEvent(null);
        }}
        onClose={() => setModalOpen(false)}
      />
    </div>
  );
}
