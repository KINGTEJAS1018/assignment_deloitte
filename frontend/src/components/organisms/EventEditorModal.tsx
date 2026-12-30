import { useEffect, useState, type FormEvent } from 'react';
import { useParseDatePhraseMutation } from '../../api/lumiApi';
import type { CalendarOccurrence, RecurrenceRule } from '../../api/types';
import { formatTimeInZone, getUserTimeZone } from '../../utils/dateTime';
import { Button, Input, Select } from '../atoms';
import { AlertBox, FormField } from '../molecules';
import styles from './EventEditorModal.module.scss';

const COMMON_ZONES = [
  'Asia/Kolkata',
  'UTC',
  'Europe/Zurich',
  'Europe/London',
  'America/New_York',
  'America/Los_Angeles',
];

function toDateTimeLocal(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export interface EventDraftPayload {
  title: string;
  description: string;
  timezone: string;
  start_at: string;
  end_at: string;
  recurrence: RecurrenceRule | null;
  edit_scope?: 'occurrence' | 'following' | 'series';
}

export function EventEditorModal({
  open,
  event,
  clashHints,
  onSave,
  onDelete,
  onClose,
}: {
  open: boolean;
  event: CalendarOccurrence | null;
  clashHints: string[];
  onSave: (payload: EventDraftPayload) => void;
  onDelete?: (eventId: string) => void;
  onClose: () => void;
}) {
  const userTz = getUserTimeZone();
  const [parseDate] = useParseDatePhraseMutation();

  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [phrase, setPhrase] = useState('');
  const [parsedHint, setParsedHint] = useState<string | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [startLocal, setStartLocal] = useState('');
  const [endLocal, setEndLocal] = useState('');
  const [timezone, setTimezone] = useState(userTz);
  const [freq, setFreq] = useState<'none' | 'daily' | 'weekly' | 'monthly'>('none');
  const [scope, setScope] = useState<'occurrence' | 'following' | 'series'>('occurrence');
  const [titleError, setTitleError] = useState('');

  useEffect(() => {
    if (!open) return;
    setTitle(event?.title ?? '');
    setDescription(event?.description ?? '');
    setTimezone(event?.timezone ?? userTz);
    setStartLocal(event ? toDateTimeLocal(event.start_at) : toDateTimeLocal(new Date().toISOString()));
    setEndLocal(
      event
        ? toDateTimeLocal(event.end_at)
        : toDateTimeLocal(new Date(Date.now() + 60 * 60 * 1000).toISOString())
    );
    setFreq(event?.recurrence?.freq ?? 'none');
    setPhrase('');
    setParsedHint(null);
    setParseError(null);
    setTitleError('');
  }, [open, event, userTz]);

  if (!open) return null;

  async function handleParse() {
    if (!phrase.trim()) return;
    setParseError(null);
    setParsedHint(null);
    try {
      const res = await parseDate({ text: phrase.trim(), timezone }).unwrap();
      setParsedHint(res.interpretation);
      const start = new Date(res.parsed_at);
      const end = new Date(start.getTime() + 60 * 60 * 1000);
      setStartLocal(toDateTimeLocal(start.toISOString()));
      setEndLocal(toDateTimeLocal(end.toISOString()));
    } catch {
      setParseError('Could not understand that phrase. Try "tomorrow 5pm" or "next Friday 3pm".');
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!title.trim()) {
      setTitleError('Title is required.');
      return;
    }
    const startIso = new Date(startLocal).toISOString();
    const endIso = new Date(endLocal).toISOString();
    if (Date.parse(endIso) <= Date.parse(startIso)) {
      setTitleError('End time must be after start time.');
      return;
    }
    setTitleError('');
    onSave({
      title: title.trim(),
      description,
      timezone,
      start_at: startIso,
      end_at: endIso,
      recurrence: freq === 'none' ? null : { freq, interval: 1 },
      edit_scope: event?.is_recurring ? scope : undefined,
    });
  }

  const zones = COMMON_ZONES.includes(userTz) ? COMMON_ZONES : [userTz, ...COMMON_ZONES];

  return (
    <div className={styles.backdrop} role="dialog" aria-modal="true" aria-labelledby="ev-title">
      <form className={styles.dialog} onSubmit={handleSubmit} noValidate>
        <h3 id="ev-title" className={styles.title}>
          {event ? 'Edit event' : 'New event'}
        </h3>

        <FormField
          id="event-title"
          label="Title *"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="e.g. Hello Foods weekly"
          errorText={titleError}
        />

        <div style={{ marginBottom: 12 }}>
          <label className={styles.label} htmlFor="event-phrase">
            When (type it in words)
          </label>
          <div className={styles.nlRow}>
            <Input
              id="event-phrase"
              value={phrase}
              onChange={(e) => setPhrase(e.target.value)}
              placeholder='Try "next Friday 5pm" or "tomorrow 10:30"'
            />
            <Button size="sm" onClick={handleParse}>
              Parse
            </Button>
          </div>
          {parsedHint && (
            <div className={styles.parsedOk}>
              <span>Understood as: <strong>{parsedHint}</strong></span>
              <span>Looks right ✓</span>
            </div>
          )}
          {parseError && <div style={{ color: 'var(--err-text)', fontSize: 12, marginTop: 4 }}>{parseError}</div>}
        </div>

        <div className={styles.row2}>
          <div>
            <label className={styles.label} htmlFor="event-start">Start</label>
            <Input
              id="event-start"
              type="datetime-local"
              value={startLocal}
              onChange={(e) => setStartLocal(e.target.value)}
            />
          </div>
          <div>
            <label className={styles.label} htmlFor="event-end">End</label>
            <Input
              id="event-end"
              type="datetime-local"
              value={endLocal}
              onChange={(e) => setEndLocal(e.target.value)}
            />
          </div>
        </div>

        <div className={styles.row2}>
          <div>
            <label className={styles.label} htmlFor="event-tz">Time zone</label>
            <Select id="event-tz" value={timezone} onChange={(e) => setTimezone(e.target.value)} style={{ width: '100%' }}>
              {zones.map((z) => (
                <option key={z} value={z}>{z}</option>
              ))}
            </Select>
            {timezone !== userTz && startLocal && (
              <div style={{ fontSize: 11.5, color: 'var(--text-3)', marginTop: 3 }}>
                Also shown as {formatTimeInZone(new Date(startLocal).toISOString(), userTz)} in {userTz}
              </div>
            )}
          </div>
          <div>
            <label className={styles.label} htmlFor="event-repeat">Repeat</label>
            <Select id="event-repeat" value={freq} onChange={(e) => setFreq(e.target.value as typeof freq)} style={{ width: '100%' }}>
              <option value="none">Does not repeat</option>
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
            </Select>
          </div>
        </div>

        {event?.is_recurring && (
          <div className={styles.scopeBox}>
            <p>Which repeating events should change?</p>
            <label className={styles.scopeOpt}>
              <input type="radio" checked={scope === 'occurrence'} onChange={() => setScope('occurrence')} />
              Only this event
            </label>
            <label className={styles.scopeOpt}>
              <input
                type="radio"
                checked={scope === 'following'}
                onChange={() => setScope('following')}
              />
              This and following events
            </label>
            <label className={styles.scopeOpt}>
              <input type="radio" checked={scope === 'series'} onChange={() => setScope('series')} />
              All events
            </label>
          </div>
        )}

        {clashHints.length > 0 && (
          <AlertBox tone="err">
            Clashes with {clashHints.join(', ')}. You can still save.
          </AlertBox>
        )}

        <div className={styles.actions}>
          {event && onDelete && (
            <Button
              onClick={() => onDelete(event.event_id)}
              style={{ marginRight: 'auto', borderColor: 'var(--err-border)', color: 'var(--err-text)' }}
            >
              Delete event
            </Button>
          )}
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary">
            Save event
          </Button>
        </div>
      </form>
    </div>
  );
}
