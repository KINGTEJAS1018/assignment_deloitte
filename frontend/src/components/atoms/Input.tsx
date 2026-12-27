import type { InputHTMLAttributes } from 'react';
import styles from './Input.module.scss';

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  tone?: 'default' | 'error' | 'warn';
}

export function Input({ tone = 'default', className = '', ...props }: InputProps) {
  const classes = [
    styles.input,
    tone === 'error' ? styles.error : '',
    tone === 'warn' ? styles.warn : '',
    className,
  ]
    .filter(Boolean)
    .join(' ');
  return <input className={classes} {...props} />;
}
