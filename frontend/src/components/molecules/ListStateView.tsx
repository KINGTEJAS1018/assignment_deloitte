import { Button, SkeletonBar } from '../atoms';
import styles from './ListStateView.module.scss';

export type ListStateKind = 'loading' | 'empty' | 'error' | 'offline' | 'no_results';

export function ListStateView({
  kind,
  title,
  description,
  actionLabel,
  onAction,
}: {
  kind: ListStateKind;
  title?: string;
  description?: string;
  actionLabel?: string;
  onAction?: () => void;
}) {
  if (kind === 'loading') {
    return (
      <div className={styles.skeletonList} aria-label="Loading">
        {[0, 1, 2, 3, 4].map((i) => (
          <div className={styles.skeletonRow} key={i}>
            <SkeletonBar width={`${65 + (i % 3) * 12}%`} height={16} />
            <SkeletonBar width="80px" height={16} />
          </div>
        ))}
      </div>
    );
  }

  const defaults: Record<ListStateKind, { icon: string; title: string; desc: string }> = {
    loading: { icon: '', title: '', desc: '' },
    empty: { icon: '📭', title: 'Nothing here yet', desc: 'Create your first item to get started.' },
    error: { icon: '⚠️', title: 'Could not load data', desc: 'Nothing was changed. Please try again.' },
    offline: {
      icon: '☁️',
      title: 'Backend not reachable',
      desc: 'Showing the last loaded list. Changes cannot be saved right now.',
    },
    no_results: {
      icon: '🔍',
      title: 'No matches found',
      desc: 'Try fewer words or clear your filters.',
    },
  };
  const info = defaults[kind];

  return (
    <div className={styles.stateCard}>
      <div className={styles.icon} aria-hidden="true">
        {info.icon}
      </div>
      <h3 className={styles.title}>{title ?? info.title}</h3>
      <p className={styles.desc}>{description ?? info.desc}</p>
      {actionLabel && onAction && (
        <Button variant={kind === 'empty' || kind === 'error' ? 'primary' : 'default'} onClick={onAction}>
          {actionLabel}
        </Button>
      )}
    </div>
  );
}

export function StaleBanner({ onRefresh }: { onRefresh: () => void }) {
  return (
    <div className={styles.staleBanner} role="status">
      <span>Out of date — changed elsewhere.</span>
      <Button size="sm" onClick={onRefresh}>
        Refresh
      </Button>
    </div>
  );
}
