import type { ButtonHTMLAttributes } from 'react';
import styles from './Button.module.scss';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'default' | 'primary';
  size?: 'md' | 'sm';
  fullWidth?: boolean;
}

export function Button({
  variant = 'default',
  size = 'md',
  fullWidth = false,
  className = '',
  type = 'button',
  ...props
}: ButtonProps) {
  const classes = [
    styles.btn,
    variant === 'primary' ? styles.primary : '',
    size === 'sm' ? styles.sm : '',
    fullWidth ? styles.full : '',
    className,
  ]
    .filter(Boolean)
    .join(' ');
  return <button type={type} className={classes} {...props} />;
}
