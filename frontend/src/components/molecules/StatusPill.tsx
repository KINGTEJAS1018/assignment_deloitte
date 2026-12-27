import { Badge } from '../atoms';
import type { ConnectionState } from '../../api/types';
import styles from './StatusPill.module.scss';

export function StatusPill({
  status,
  baseUrl,
  onClick,
}: {
  status: ConnectionState;
  baseUrl: string;
  onClick: () => void;
}) {
  const host = baseUrl.replace(/^https?:\/\//, '');
  const map: Record<ConnectionState, { tone: 'ok' | 'warn' | 'err' | 'neutral'; label: string }> = {
    connected: { tone: 'ok', label: `Connected · ${host}` },
    wrong_token: { tone: 'warn', label: 'Token rejected' },
    timeout: { tone: 'warn', label: 'Slow reply' },
    unreachable: { tone: 'err', label: 'Not reachable' },
    connecting: { tone: 'neutral', label: 'Connecting…' },
    disconnected: { tone: 'neutral', label: 'Disconnected' },
  };
  const info = map[status];

  return (
    <button type="button" className={styles.pill} onClick={onClick} title="Connection details">
      <Badge tone={info.tone}>● {info.label}</Badge>
    </button>
  );
}
