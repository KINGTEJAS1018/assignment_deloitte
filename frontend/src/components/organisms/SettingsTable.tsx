import { Badge, Button, Input } from '../atoms';
import type { SystemSettingsResponse } from '../../api/types';
import styles from './SettingsTable.module.scss';

export function SettingsTable({
  settings,
  draft,
  fieldErrors,
  saveMessage,
  isSaving,
  onChange,
  onDiscard,
  onSave,
}: {
  settings: SystemSettingsResponse;
  draft: Record<string, string>;
  fieldErrors: Record<string, string>;
  saveMessage: string | null;
  isSaving: boolean;
  onChange: (key: string, value: string) => void;
  onDiscard: () => void;
  onSave: () => void;
}) {
  return (
    <section className={`lumi-card ${styles.card}`}>
      <div className={styles.header}>
        <div>
          <h2 className={styles.title}>Settings</h2>
          <p className={styles.desc}>
            Change what is safe while Lumi is running. Settings that need a restart say so.
          </p>
        </div>
        <div className={styles.actions}>
          <Button onClick={onDiscard}>Discard</Button>
          <Button variant="primary" onClick={onSave} disabled={isSaving}>
            {isSaving ? 'Saving…' : 'Save changes'}
          </Button>
        </div>
      </div>

      {saveMessage && <p className={styles.message}>{saveMessage}</p>}

      <table className={styles.table}>
        <thead>
          <tr>
            <th>Setting</th>
            <th>Value</th>
            <th>When it applies</th>
          </tr>
        </thead>
        <tbody>
          {[...Object.keys(settings.values)]
            .sort((a, b) => Number(settings.editable.includes(b)) - Number(settings.editable.includes(a)))
            .map((key) => {
            const isEditable = settings.editable.includes(key);
            const needsRestart = settings.restart_required.includes(key);
            const err = fieldErrors[key];
            return (
              <tr key={key}>
                <td>
                  <div className={styles.name}>{key}</div>
                </td>
                <td>
                  <Input
                    value={draft[key] ?? ''}
                    disabled={!isEditable}
                    tone={err ? 'error' : 'default'}
                    onChange={(e) => onChange(key, e.target.value)}
                  />
                  {err && <div className={styles.errorMsg}>{err}</div>}
                </td>
                <td>
                  {needsRestart ? (
                    <Badge tone="warn">Needs restart</Badge>
                  ) : isEditable ? (
                    <Badge tone="ok">Applies now</Badge>
                  ) : (
                    <Badge tone="neutral">Read only</Badge>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
