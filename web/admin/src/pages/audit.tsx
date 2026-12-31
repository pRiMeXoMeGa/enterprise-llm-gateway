import { useInfiniteQuery, useMutation } from "@tanstack/react-query";
import { ArrowRight, Download } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call } from "@/api/client";
import { type AuditEvent, type Organization, useMemberNames } from "@/api/queries";
import { DataTable } from "@/components/data-table";
import { Badge, PageHeader, SidePanel } from "@/components/page";
import { Empty, Failed, FormMessage, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { NativeSelect } from "@/components/ui/input";
import { useDates } from "@/lib/dates";

const PERIODS = { today: 1, week: 7, month: 30, all: 0 } as const;
type Period = keyof typeof PERIODS;
type Shown = "changes" | "refused" | "everything";

function sinceOf(period: Period): string | undefined {
  const days = PERIODS[period];
  if (!days) return undefined;
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  start.setDate(start.getDate() - (days - 1));
  return start.toISOString();
}

/** What the log is asked for: refused tries are reads, so they show only with reads. */
function queryOf(period: Period, shown: Shown, actor: string) {
  const since = sinceOf(period);
  return {
    ...(since ? { from: since } : {}),
    ...(actor ? { actor_id: actor } : {}),
    ...(shown === "refused" ? { succeeded: "false", include_reads: "true" } : {}),
    ...(shown === "everything" ? { include_reads: "true" } : {}),
  };
}

/** Values in an entry, said simply: lists and records as short text. */
const valueText = (value: unknown): string =>
  value === null || value === undefined
    ? ""
    : typeof value === "object"
      ? JSON.stringify(value)
      : String(value);

export function AuditPage({ org }: { org: Organization }) {
  const { t, i18n } = useTranslation();
  const { clock, day } = useDates();
  const [period, setPeriod] = useState<Period>("week");
  const [shown, setShown] = useState<Shown>("changes");
  const [actor, setActor] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const names = useMemberNames(org).data ?? [];
  const path = { organization_id: org.id };
  const query = queryOf(period, shown, actor);
  const events = useInfiniteQuery({
    queryKey: ["org", org.id, "audit", query],
    initialPageParam: "",
    // The list as JSON; the same operation gives a file for the export.
    queryFn: ({ pageParam }) =>
      call(
        api.GET("/organizations/{organization_id}/audit-events", {
          params: {
            path,
            query: { ...query, limit: 50, ...(pageParam ? { cursor: pageParam } : {}) } as never,
          },
        }),
      ) as Promise<{ items: AuditEvent[]; next_cursor: string | null }>,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const check = useMutation({
    mutationFn: () =>
      call(api.POST("/organizations/{organization_id}/audit-events/verify", { params: { path } })),
  });
  const exportFile = useMutation({
    mutationFn: async () => {
      const address = `/api/v1/organizations/${org.id}/audit-events?${new URLSearchParams(query)}`;
      const answer = await fetch(address, { headers: { Accept: "text/csv" }, credentials: "same-origin" });
      if (!answer.ok) throw new Error("export");
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await answer.blob());
      link.download = `audit-log-${new Date().toISOString().slice(0, 10)}.csv`;
      link.click();
      URL.revokeObjectURL(link.href);
    },
  });

  const rows = events.data?.pages.flatMap((p) => p.items) ?? [];
  const entry = rows.find((e) => e.id === chosen);
  const who = (e: AuditEvent) =>
    e.actor_kind === "system"
      ? t("audit.system")
      : (names.find((n) => n.user_id === e.actor_id)?.display_name ?? t("audit.someone"));
  const did = (e: AuditEvent) => {
    const key = `audit.actions.${e.action.replace(".", "_")}`;
    return i18n.exists(key) ? t(key as "audit.actions.role_give") : t("audit.otherAction");
  };
  const isToday = (iso: string) => new Date(iso).toDateString() === new Date().toDateString();

  return (
    <div className="grid gap-6">
      <PageHeader
        title={t("audit.title")}
        text={t("audit.intro")}
        actions={
          <>
            <Button onClick={() => check.mutate()} disabled={check.isPending}>
              {t("audit.check")}
            </Button>
            <Button onClick={() => exportFile.mutate()} disabled={exportFile.isPending}>
              <Download aria-hidden />
              {t("audit.export")}
            </Button>
          </>
        }
      />
      {check.data && (
        <p role="status" className="rounded-md border p-3 text-sm">
          {check.data.is_intact
            ? t("audit.intact", { count: check.data.entries })
            : t("audit.broken", { position: check.data.first_broken_position })}
        </p>
      )}
      <FormMessage error={check.error} />
      {exportFile.isError && (
        <p role="alert" className="text-sm text-destructive">
          {t("errors.unknown")}
        </p>
      )}
      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <div className="grid content-start gap-4">
          <div className="flex flex-wrap gap-3">
            <Field label={t("audit.period")}>
              {(control) => (
                <NativeSelect
                  {...control}
                  value={period}
                  onChange={(e) => setPeriod(e.target.value as Period)}
                >
                  {(Object.keys(PERIODS) as Period[]).map((p) => (
                    <option key={p} value={p}>
                      {t(`audit.periods.${p}`)}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </Field>
            <Field label={t("audit.person")}>
              {(control) => (
                <NativeSelect {...control} value={actor} onChange={(e) => setActor(e.target.value)}>
                  <option value="">{t("audit.anyone")}</option>
                  {names.map((n) => (
                    <option key={n.user_id} value={n.user_id}>
                      {n.display_name}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </Field>
            <Field label={t("audit.result")}>
              {(control) => (
                <NativeSelect {...control} value={shown} onChange={(e) => setShown(e.target.value as Shown)}>
                  <option value="changes">{t("audit.shown.changes")}</option>
                  <option value="refused">{t("audit.shown.refused")}</option>
                  <option value="everything">{t("audit.shown.everything")}</option>
                </NativeSelect>
              )}
            </Field>
          </div>
          {events.isPending ? (
            <Loading />
          ) : events.isError ? (
            <Failed error={events.error} onRetry={() => void events.refetch()} />
          ) : rows.length === 0 ? (
            <Empty title={t("audit.none")} />
          ) : (
            <DataTable
              caption={t("audit.title")}
              rows={rows}
              rowKey={(e) => e.id}
              columns={[
                {
                  key: "time",
                  title: t("audit.time"),
                  cell: (e) => (
                    <span className="font-mono text-xs">
                      {isToday(e.happened_at) ? clock(e.happened_at) : day(e.happened_at)}
                    </span>
                  ),
                },
                { key: "who", title: t("audit.who"), cell: who },
                {
                  key: "what",
                  title: t("audit.what"),
                  cell: (e) => (
                    <button
                      type="button"
                      onClick={() => setChosen(e.id)}
                      aria-pressed={e.id === chosen}
                      className="text-start underline-offset-4 hover:underline"
                    >
                      {did(e)}
                    </button>
                  ),
                },
                {
                  key: "result",
                  title: t("audit.result"),
                  cell: (e) => (
                    <Badge tone={e.succeeded ? "good" : "stop"}>
                      {e.succeeded ? t("audit.done") : t("audit.refused")}
                    </Badge>
                  ),
                },
              ]}
            />
          )}
          {events.hasNextPage && (
            <div>
              <Button onClick={() => void events.fetchNextPage()} disabled={events.isFetchingNextPage}>
                {t("common.showMore")}
              </Button>
            </div>
          )}
        </div>
        {entry ? (
          <SidePanel title={t("audit.entryTitle", { who: who(entry), what: did(entry) })}>
            <p className="text-sm text-muted-foreground">
              {day(entry.happened_at)} {clock(entry.happened_at)}
            </p>
            <Changes before={entry.before_value} after={entry.after_value} />
            {entry.reason && <p className="rounded-md bg-muted p-3 text-sm">{entry.reason}</p>}
            <dl className="grid gap-2 border-t pt-3 text-sm">
              <div className="flex justify-between gap-4">
                <dt className="text-muted-foreground">{t("audit.address")}</dt>
                <dd className="font-mono text-xs">{entry.ip_address ?? t("common.noData")}</dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-muted-foreground">{t("audit.entry")}</dt>
                <dd className="font-mono text-xs">{entry.id.slice(0, 13)}</dd>
              </div>
            </dl>
            <p className="text-sm text-muted-foreground">{t("audit.cannotChange")}</p>
          </SidePanel>
        ) : (
          <p className="text-sm text-muted-foreground">{t("audit.choose")}</p>
        )}
      </div>
    </div>
  );
}

/** Each value before and after the change, field by field. */
function Changes({ before, after }: { before: unknown; after: unknown }) {
  const { t, i18n } = useTranslation();
  const label = (field: string) =>
    !field
      ? t("audit.value")
      : i18n.exists(`audit.fields.${field}`)
        ? t(`audit.fields.${field}` as "audit.fields.status")
        : field;
  const asRecord = (v: unknown) =>
    v && typeof v === "object" && !Array.isArray(v)
      ? (v as Record<string, unknown>)
      : v === null || v === undefined
        ? {}
        : { "": v };
  const was = asRecord(before);
  const now = asRecord(after);
  const fields = [...new Set([...Object.keys(was), ...Object.keys(now)])];
  if (fields.length === 0) return null;
  return (
    <dl className="grid gap-3 border-t pt-3">
      {fields.map((field) => (
        <div key={field} className="grid gap-1">
          <dt className="text-sm text-muted-foreground">{label(field)}</dt>
          <dd className="flex flex-wrap items-center gap-2 text-sm">
            {field in was && (
              <>
                <span className="sr-only">{t("changes.was")}</span>
                <s className="text-muted-foreground">{valueText(was[field])}</s>
                <ArrowRight className="size-3 rtl:-scale-x-100" aria-hidden />
              </>
            )}
            <span className="sr-only">{t("changes.now")}</span>
            <span className="font-medium break-all">
              {field in now ? valueText(now[field]) : t("audit.removed")}
            </span>
          </dd>
        </div>
      ))}
    </dl>
  );
}
