import { useState } from 'react';
import { Badge, Button, Select } from '../atoms';
import { computeLineDiff } from '../../utils/lineDiff';
import type { HistoryEntry } from '../../api/types';
import styles from './NoteHistoryCompare.module.scss';

export function NoteHistoryCompare({
  entries,
  currentVersion,
  onRestoreVersion,
  onBack,
}: {
  entries: HistoryEntry[];
  currentVersion: number;
  onRestoreVersion: (version: number) => void;
  onBack: () => void;
}) {
  const sorted = [...entries].sort((a, b) => b.version - a.version);
  const [leftVer, setLeftVer] = useState<number>(sorted[1]?.version ?? sorted[0]?.version ?? 1);
  const [rightVer, setRightVer] = useState<number>(sorted[0]?.version ?? currentVersion);

  const leftEntry = sorted.find((e) => e.version === leftVer);
  const rightEntry = sorted.find((e) => e.version === rightVer);
  const leftText = String(leftEntry?.snapshot?.content ?? '');
  const rightText = String(rightEntry?.snapshot?.content ?? '');
  const diff = computeLineDiff(leftText, rightText);

  return (
    <div className={styles.wrap}>
      <aside className={`lumi-card ${styles.versions}`}>
        <h4>Versions</h4>
        {sorted.map((entry) => (
          <button
            key={entry.id}
            type="button"
            className={`${styles.verItem} ${entry.version === leftVer ? styles.verActive : ''}`}
            onClick={() => setLeftVer(entry.version)}
          >
            <strong>
              v{entry.version} {entry.version === currentVersion ? '(current)' : ''}
            </strong>
            <span>{entry.operation} · {entry.changed_by}</span>
          </button>
        ))}
      </aside>

      <section className={`lumi-card ${styles.diffCard}`}>
        <div className={styles.diffHeader}>
          <div className={styles.selectors}>
            <span>Compare</span>
            <Select value={leftVer} onChange={(e) => setLeftVer(Number(e.target.value))}>
              {sorted.map((e) => (
                <option key={e.id} value={e.version}>v{e.version}</option>
              ))}
            </Select>
            <span>→</span>
            <Select value={rightVer} onChange={(e) => setRightVer(Number(e.target.value))}>
              {sorted.map((e) => (
                <option key={e.id} value={e.version}>v{e.version}</option>
              ))}
            </Select>
            <Badge tone="ok">+{diff.added} added</Badge>
            <Badge tone="err">-{diff.removed} removed</Badge>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <Button size="sm" onClick={onBack}>Back to note</Button>
            <Button
              size="sm"
              variant="primary"
              disabled={leftVer === currentVersion}
              onClick={() => onRestoreVersion(leftVer)}
            >
              Restore v{leftVer}
            </Button>
          </div>
        </div>

        <div className={styles.diffBox}>
          {diff.lines.map((line, i) => (
            <div
              key={i}
              className={`${styles.line} ${
                line.type === 'add' ? styles.add : line.type === 'remove' ? styles.remove : ''
              }`}
            >
              {line.type === 'add' ? '+ ' : line.type === 'remove' ? '- ' : '  '}
              {line.text || ' '}
            </div>
          ))}
        </div>

        <div className={styles.hint}>
          Restoring makes a new version (v{currentVersion + 1}) with the old text. Nothing is deleted from history.
        </div>
      </section>
    </div>
  );
}
