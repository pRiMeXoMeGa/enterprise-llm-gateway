import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiFailure, type Versioned } from "@/api/client";
import { queryClient } from "@/api/queries";
import { changedMeanwhile, onlyChanged } from "@/lib/changes";
import { Button } from "./ui/button";

type Options<T> = {
  queryKey: readonly unknown[];
  read: () => Promise<Versioned<T>>;
  /** Sends the changed fields with the version they were made on. */
  save: (changes: Partial<T>, etag: string) => Promise<Versioned<T>>;
  /** Runs after a save went through, such as refreshing a list that shows the record. */
  onSaved?: () => unknown;
};

/** A form for one record. A change goes with the version it was made on; when someone else changed the record
 * meanwhile, `newest` holds their version, and the person keeps theirs or tries their own change again. */
export function useVersionedForm<T extends object>({ queryKey, read, save, onSaved }: Options<T>) {
  const query = useQuery({ queryKey, queryFn: read });
  const [base, setBase] = useState<Versioned<T> | null>(null);
  const [edited, setEdited] = useState<T | null>(null);
  const [newest, setNewest] = useState<Versioned<T> | null>(null);
  const shown = base ?? query.data ?? null;
  const values = edited ?? shown?.data ?? null;

  const adopt = (version: Versioned<T>) => {
    queryClient.setQueryData(queryKey, version);
    setBase(version);
    setEdited(null);
    setNewest(null);
  };
  // The change is worked out against the version it was made on, and sent with the version it is meant for.
  const mutation = useMutation({
    mutationFn: ({ changes, etag }: { changes: Partial<T>; etag: string }) => save(changes, etag),
    onSuccess: (version) => {
      adopt(version);
      return onSaved?.();
    },
    onError: async (e) => {
      if (e instanceof ApiFailure && e.code === "changed_by_someone_else") setNewest(await read());
    },
  });
  const changesOf = (patch: Partial<T> = {}) =>
    shown && values ? onlyChanged(shown.data, { ...values, ...patch }) : {};

  return {
    query,
    values,
    read: shown?.data ?? null,
    newest: newest?.data ?? null,
    dirty: Object.keys(changesOf()).length > 0,
    change: (patch: Partial<T>) => {
      if (values) setEdited({ ...values, ...patch });
    },
    /** Saves what was changed, and `patch` with it, such as a button that suspends someone. */
    // The form shows the saved version only once the server took it: a refused or cancelled save changes nothing.
    save: (patch: Partial<T> = {}) => {
      if (!shown || !values) return;
      mutation.mutate({ changes: changesOf(patch), etag: shown.etag });
    },
    /** Sends the same change again, now on the newest version. */
    retry: () => {
      if (newest && mutation.variables) mutation.mutate({ ...mutation.variables, etag: newest.etag });
    },
    /** Drops the change and shows the newest version. */
    keepTheirs: () => {
      if (newest) adopt(newest);
    },
    saving: mutation.isPending,
    saved: mutation.isSuccess && !edited,
    error: newest ? null : mutation.error,
  };
}

type PanelProps<T, K extends keyof T> = {
  read: T;
  newest: T;
  fields: K[];
  label: (field: K) => string;
  show?: (field: K, value: unknown) => string;
  onRetry: () => void;
  onKeep: () => void;
};

/** Says what someone else changed while this person was working, and lets them choose. */
export function ChangedMeanwhile<T extends object, K extends keyof T>({
  read,
  newest,
  fields,
  label,
  show,
  onRetry,
  onKeep,
}: PanelProps<T, K>) {
  const { t } = useTranslation();
  const differences = changedMeanwhile(read, newest, fields);
  const text = (field: K, value: unknown) => {
    if (show) return show(field, value);
    if (typeof value === "boolean") return value ? t("common.on") : t("common.off");
    if (value === null || value === undefined || value === "") return t("common.noData");
    return String(value);
  };
  return (
    <div role="alert" className="grid gap-3 rounded-lg border border-foreground/30 bg-muted p-4">
      <p className="font-medium">{t("changes.title")}</p>
      <p className="text-sm text-muted-foreground">{t("changes.text")}</p>
      {differences.length > 0 ? (
        <ul className="grid gap-1 text-sm">
          {differences.map((d) => (
            <li key={String(d.field)}>
              <span className="font-medium">{label(d.field)}</span>
              {": "}
              <span className="sr-only">{t("changes.was")}</span>
              <s className="text-muted-foreground">{text(d.field, d.before)}</s>{" "}
              <ArrowRight className="inline size-3 rtl:-scale-x-100" aria-hidden />{" "}
              <span className="sr-only">{t("changes.now")}</span>
              <span>{text(d.field, d.after)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm">{t("changes.otherFields")}</p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="main" onClick={onRetry}>
          {t("changes.retry")}
        </Button>
        <Button onClick={onKeep}>{t("changes.keep")}</Button>
      </div>
    </div>
  );
}
