import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

// One main action per page, in black. Red is only for stopping something. At least 44 pixels high on a phone.
export const buttonStyles = cva(
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-md px-4 text-sm font-medium whitespace-nowrap transition-colors disabled:pointer-events-none disabled:opacity-50 sm:min-h-9 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        main: "bg-primary text-primary-foreground hover:bg-primary/90",
        quiet: "border border-input bg-background hover:bg-muted",
        stop: "bg-destructive text-destructive-foreground hover:bg-destructive/90",
        ghost: "hover:bg-muted",
        link: "min-h-0 px-0 text-link underline underline-offset-4 sm:min-h-0",
      },
      size: { normal: "", icon: "size-11 px-0 sm:size-9" },
    },
    defaultVariants: { variant: "quiet", size: "normal" },
  },
);

export type ButtonProps = ComponentProps<"button"> & VariantProps<typeof buttonStyles>;

export function Button({ className, variant, size, type = "button", ...props }: ButtonProps) {
  return <button type={type} className={cn(buttonStyles({ variant, size }), className)} {...props} />;
}
