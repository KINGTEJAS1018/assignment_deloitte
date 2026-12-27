import type { SelectHTMLAttributes } from 'react';
import styles from './Select.module.scss';

export function Select({ className = '', ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={`${styles.select} ${className}`.trim()} {...props} />;
}
