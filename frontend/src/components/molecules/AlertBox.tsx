import type { ReactNode } from 'react';
import styles from './AlertBox.module.scss';

export function AlertBox({
  tone,
  children,
}: {
  tone: 'warn' | 'err' | 'info';
  children: ReactNode;
}) {
  return (
    <div className={`${styles.alert} ${styles[tone]}`} role="alert">
      {children}
    </div>
  );
}
