/** The product mark: many lines meeting in one gate. Decorative; the product name is always written beside it. */
export function Logo({ className = "size-9" }: { className?: string }) {
  return (
    <svg viewBox="0 0 36 36" className={className} aria-hidden="true" focusable="false">
      <rect width="36" height="36" rx="8" className="fill-primary" />
      <path
        d="M9 12c6 0 7 6 9 6s3-6 9-6M9 24c6 0 7-6 9-6s3 6 9 6M9 18h18"
        className="stroke-primary-foreground"
        strokeWidth="2"
        fill="none"
        strokeLinecap="round"
      />
    </svg>
  );
}
