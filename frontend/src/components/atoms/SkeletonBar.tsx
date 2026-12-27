import styles from './SkeletonBar.module.scss';

export function SkeletonBar({ width = '100%', height = 14 }: { width?: string; height?: number }) {
  return <div className={styles.bar} style={{ width, height }} aria-hidden="true" />;
}
