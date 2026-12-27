import type { TextareaHTMLAttributes } from 'react';
import styles from './Textarea.module.scss';

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  hasError?: boolean;
}

export function Textarea({ hasError = false, className = '', ...props }: TextareaProps) {
  return (
    <textarea
      className={`${styles.textarea} ${hasError ? styles.error : ''} ${className}`.trim()}
      {...props}
    />
  );
}
