import { Badge } from '../atoms';
import { StatusPill } from '../molecules';
import type { ConnectionState } from '../../api/types';
import styles from './TopBar.module.scss';

export function TopBar({
  title,
  dryRunOn,
  status,
  baseUrl,
  todayCostUsd,
  onSearchClick,
  onStatusClick,
}: {
  title: string;
  dryRunOn: boolean;
  status: ConnectionState;
  baseUrl: string;
  todayCostUsd: number;
  onSearchClick: () => void;
  onStatusClick: () => void;
}) {
  return (
    <header className={styles.topbar}>
      <div className={styles.left}>
        <h1 className={styles.title}>{title}</h1>
        {dryRunOn && <Badge tone="warn">Dry run</Badge>}
      </div>
      <div className={styles.right}>
        <button type="button" className={styles.searchTrigger} onClick={onSearchClick}>
          Ask or search
        </button>
        <StatusPill status={status} baseUrl={baseUrl} onClick={onStatusClick} />
        <span className={styles.cost}>${todayCostUsd.toFixed(2)} today</span>
      </div>
    </header>
  );
}
