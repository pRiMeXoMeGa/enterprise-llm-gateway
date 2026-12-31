import { useNavigate } from "@tanstack/react-router";
import { Search } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

export type SearchPage = { to: string; title: string; group: string };

/** Ctrl+K: find a page by its name and go there. Only pages the person may open are listed. Enter opens the
 * first one; Tab moves through the rest. */
export function SearchDialog({
  open,
  onOpenChange,
  pages,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  pages: SearchPage[];
}) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const words = text.trim().toLocaleLowerCase(i18n.language);
  const found = pages.filter((p) => !words || p.title.toLocaleLowerCase(i18n.language).includes(words));
  const go = (page: SearchPage | undefined) => {
    if (!page) return;
    onOpenChange(false);
    setText("");
    void navigate({ to: page.to });
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    go(found[0]);
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t("frame.searchTitle")}>
      <form onSubmit={submit} className="relative">
        <Search
          className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
          aria-hidden
        />
        <Input
          type="search"
          aria-label={t("frame.search")}
          className="ps-9"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </form>
      <div aria-live="polite">
        {found.length === 0 ? (
          <p className="p-3 text-sm text-muted-foreground">{t("frame.searchEmpty")}</p>
        ) : (
          <ul className="grid gap-1">
            {found.map((p) => (
              <li key={p.to}>
                <button
                  type="button"
                  onClick={() => go(p)}
                  className="flex min-h-11 w-full items-center justify-between gap-4 rounded-md px-3 text-start text-sm hover:bg-muted sm:min-h-9"
                >
                  <span>{p.title}</span>
                  <span className="text-xs text-muted-foreground">{p.group}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Dialog>
  );
}
