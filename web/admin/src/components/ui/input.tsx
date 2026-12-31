import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

export const fieldStyles =
  "block min-h-11 w-full rounded-md border border-input bg-background px-3 text-base text-foreground placeholder:text-muted-foreground aria-invalid:border-destructive sm:min-h-9 sm:text-sm";

export function Input({ className, ...props }: ComponentProps<"input">) {
  return <input className={cn(fieldStyles, className)} {...props} />;
}

/** A native list to choose from: it works with every keyboard, screen reader and phone. */
export function NativeSelect({ className, ...props }: ComponentProps<"select">) {
  return <select className={cn(fieldStyles, "pe-8", className)} {...props} />;
}
