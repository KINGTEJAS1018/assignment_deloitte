import { Badge } from '../atoms';

export type SaveStatusKind = 'idle' | 'saved' | 'saving' | 'retrying' | 'error';

export function SaveStatusPill({
  status,
  attempt,
  maxAttempts,
  label,
}: {
  status: SaveStatusKind;
  attempt?: number;
  maxAttempts?: number;
  label?: string;
}) {
  if (status === 'idle') return null;
  if (status === 'saved') return <Badge tone="ok">{label ?? 'Saved — reached backend'}</Badge>;
  if (status === 'saving') return <Badge tone="neutral">Saving…</Badge>;
  if (status === 'retrying') {
    return (
      <Badge tone="warn">
        Retrying {attempt ?? 1} of {maxAttempts ?? 3} — same request, no duplicate
      </Badge>
    );
  }
  return <Badge tone="err">{label ?? 'Not saved — kept here. Try again.'}</Badge>;
}
