import { Button } from '../atoms';
import styles from './BannerSlot.module.scss';

export interface ActiveBanner {
  tone: 'warn' | 'err' | 'info' | 'dryrun';
  message: string;
  actionLabel: string;
  onAction: () => void;
}

export function BannerSlot({ banner }: { banner: ActiveBanner | null }) {
  if (!banner) return null;
  return (
    <div className={`${styles.slot} ${styles[banner.tone]}`} role="alert">
      <span>{banner.message}</span>
      <Button size="sm" onClick={banner.onAction}>
        {banner.actionLabel}
      </Button>
    </div>
  );
}
