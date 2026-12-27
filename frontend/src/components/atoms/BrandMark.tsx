import styles from './BrandMark.module.scss';

export function BrandMark({ size = 'sm' }: { size?: 'sm' | 'md' }) {
  return (
    <span className={`${styles.mark} ${styles[size]}`} aria-hidden="true">
      ✦
    </span>
  );
}
