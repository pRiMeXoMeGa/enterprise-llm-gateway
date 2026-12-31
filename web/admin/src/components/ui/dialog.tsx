import { Dialog as Base } from "@base-ui/react/dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { cn } from "@/lib/utils";

type DialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
};

/** A dialog on a computer; on a phone it fills the screen, like a page of its own. */
export function Dialog({ open, onOpenChange, title, description, children, className }: DialogProps) {
  const { t } = useTranslation();
  return (
    <Base.Root open={open} onOpenChange={onOpenChange}>
      <Base.Portal>
        <Base.Backdrop className="fixed inset-0 bg-black/40 data-[ending-style]:opacity-0 data-[starting-style]:opacity-0" />
        <Base.Viewport className="fixed inset-0 grid sm:place-items-center">
          <Base.Popup
            className={cn(
              "relative flex h-full w-full flex-col gap-4 overflow-y-auto bg-background p-6 shadow-lg sm:h-auto sm:max-h-[85vh] sm:max-w-lg sm:rounded-lg sm:border",
              className,
            )}
          >
            <div className="flex items-start justify-between gap-4">
              <div className="grid gap-1">
                <Base.Title className="text-lg font-semibold">{title}</Base.Title>
                {description && (
                  <Base.Description className="text-sm text-muted-foreground">{description}</Base.Description>
                )}
              </div>
              <Base.Close
                className="inline-flex size-11 items-center justify-center rounded-md hover:bg-muted sm:size-9"
                aria-label={t("common.close")}
              >
                <X className="size-4" aria-hidden />
              </Base.Close>
            </div>
            {children}
          </Base.Popup>
        </Base.Viewport>
      </Base.Portal>
    </Base.Root>
  );
}
