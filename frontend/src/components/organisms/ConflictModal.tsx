import { Button } from '../atoms';
import styles from './ConflictModal.module.scss';

export interface ConflictModalProps {
  open: boolean;
  entityLabel: string;
  baseVersion: number;
  serverVersion: number;
  yoursText: string;
  theirsText: string;
  combinedHint?: string;
  onKeepMine: () => void;
  onTakeTheirs: () => void;
  onCombine: () => void;
  onCancel: () => void;
}

export function ConflictModal({
  open,
  entityLabel,
  baseVersion,
  serverVersion,
  yoursText,
  theirsText,
  combinedHint,
  onKeepMine,
  onTakeTheirs,
  onCombine,
  onCancel,
}: ConflictModalProps) {
  if (!open) return null;

  return (
    <div className={styles.backdrop} role="dialog" aria-modal="true" aria-labelledby="conflict-title">
      <div className={styles.dialog}>
        <h3 id="conflict-title" className={styles.title}>
          This {entityLabel} changed somewhere else
        </h3>
        <p className={styles.subtitle}>
          You edited version {baseVersion}. While you were editing, version {serverVersion} was saved.
          Choose what to keep.
        </p>

        <div className={styles.grid}>
          <div className={styles.pane}>
            <h4>Yours (v{baseVersion}, not saved)</h4>
            <pre>{yoursText}</pre>
          </div>
          <div className={styles.pane}>
            <h4>Elsewhere (v{serverVersion}, saved)</h4>
            <pre>{theirsText}</pre>
          </div>
        </div>

        {combinedHint && <div className={styles.combined}>{combinedHint}</div>}

        <div className={styles.actions}>
          <Button onClick={onCancel}>Cancel</Button>
          <Button onClick={onKeepMine}>Keep mine</Button>
          <Button onClick={onTakeTheirs}>Take theirs</Button>
          <Button variant="primary" onClick={onCombine}>
            Combine
          </Button>
        </div>
      </div>
    </div>
  );
}
