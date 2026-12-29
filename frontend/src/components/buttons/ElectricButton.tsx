import type { ButtonHTMLAttributes, ReactNode } from 'react';

export interface ElectricButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'subtle' | 'danger';
  size?: 'sm' | 'md' | 'lg';
  loading?: boolean;
  fullWidth?: boolean;
  children: ReactNode;
}

export function ElectricButton({
  variant = 'primary',
  size = 'md',
  loading = false,
  fullWidth = false,
  disabled,
  className = '',
  children,
  type = 'button',
  ...props
}: ElectricButtonProps) {
  const isDisabled = disabled || loading;

  const classes = [
    'electric-btn',
    `electric-btn--${variant}`,
    `electric-btn--${size}`,
    fullWidth ? 'electric-btn--full' : '',
    loading ? 'electric-btn--loading' : '',
    className,
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <button
      type={type}
      className={classes}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      {...props}
    >
      {variant === 'primary' && (
        <span className="electric-btn__glow" aria-hidden="true" />
      )}
      <span className="electric-btn__content">
        {loading && <span className="electric-btn__spinner" aria-hidden="true" />}
        <span>{children}</span>
      </span>
    </button>
  );
}
