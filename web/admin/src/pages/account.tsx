import { useMutation } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call } from "@/api/client";
import {
  type Me,
  queryClient,
  type SecondFactor,
  type Session,
  useMethods,
  useMySecondFactors,
  useMySessions,
} from "@/api/queries";
import { AddApp } from "@/components/add-app";
import { useConfirmed } from "@/components/confirm";
import { DataTable } from "@/components/data-table";
import { Empty, Failed, FormMessage, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, NativeSelect } from "@/components/ui/input";
import { LANGUAGES } from "@/i18n";
import { signOut } from "@/session";

function Section({ title, text, children }: { title: string; text: string; children: ReactNode }) {
  const id = `section-${title.replace(/\W+/g, "-")}`;
  return (
    <section aria-labelledby={id} className="grid gap-4 border-t py-6 md:grid-cols-[16rem_1fr] md:gap-8">
      <div className="grid content-start gap-1">
        <h2 id={id} className="font-semibold">
          {title}
        </h2>
        <p className="text-sm text-muted-foreground">{text}</p>
      </div>
      <div className="grid min-w-0 content-start gap-4">{children}</div>
    </section>
  );
}

function Row({
  title,
  detail,
  children,
}: {
  title: string;
  detail?: string | undefined;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-3 last:border-b-0">
      <div className="grid">
        <span className="text-sm font-medium">{title}</span>
        {detail && <span className="text-sm text-muted-foreground">{detail}</span>}
      </div>
      {children}
    </div>
  );
}

function useDates() {
  const { i18n } = useTranslation();
  const day = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" });
  const moment = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" });
  return {
    day: (iso: string) => day.format(new Date(iso)),
    moment: (iso: string) => moment.format(new Date(iso)),
  };
}

function AboutYou({ me }: { me: NonNullable<Me> }) {
  const { t } = useTranslation();
  const [name, setName] = useState(me.user.display_name);
  const [language, setLanguage] = useState(me.user.language ?? "en");
  const save = useMutation({
    mutationFn: () => call(api.PATCH("/me", { body: { display_name: name.trim(), language } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["me"] }),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (name.trim()) save.mutate();
  };
  return (
    <Section title={t("account.about")} text={t("account.aboutText")}>
      <form id="about-you" onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
        <Field label={t("common.name")} error={name.trim() ? undefined : t("common.required")}>
          {(control) => (
            <Input {...control} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
          )}
        </Field>
        <Field label={t("account.language")}>
          {(control) => (
            <NativeSelect {...control} value={language} onChange={(e) => setLanguage(e.target.value)}>
              {LANGUAGES.map((l) => (
                <option key={l} value={l}>
                  {t(`account.languages.${l}`)}
                </option>
              ))}
            </NativeSelect>
          )}
        </Field>
        <div className="flex items-center gap-3 sm:col-span-2">
          <Button type="submit" variant="main" disabled={save.isPending}>
            {t("common.save")}
          </Button>
          {save.isSuccess && (
            <span role="status" className="text-sm text-muted-foreground">
              {t("account.saved")}
            </span>
          )}
        </div>
        <div className="sm:col-span-2">
          <FormMessage error={save.error} />
        </div>
      </form>
      <Row title={t("common.email")} detail={me.user.contact_email} />
    </Section>
  );
}

function ChangePassword({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useTranslation();
  const [confirmed, confirmDialog] = useConfirmed();
  const [values, setValues] = useState({ current_password: "", new_password: "" });
  const change = useMutation({
    mutationFn: () => confirmed(() => call(api.POST("/me/password", { body: values }))),
    onSuccess: () => {
      setValues({ current_password: "", new_password: "" });
      void queryClient.invalidateQueries({ queryKey: ["me", "sessions"] });
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    change.mutate();
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t("account.changePassword")}>
      {change.isSuccess ? (
        <p role="status">{t("account.passwordChanged")}</p>
      ) : (
        <form onSubmit={submit} className="grid gap-4">
          <Field label={t("account.currentPassword")}>
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="current-password"
                required
                value={values.current_password}
                onChange={(e) => setValues({ ...values, current_password: e.target.value })}
              />
            )}
          </Field>
          <Field label={t("account.newPassword")} hint={t("common.passwordRules")}>
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="new-password"
                required
                minLength={8}
                value={values.new_password}
                onChange={(e) => setValues({ ...values, new_password: e.target.value })}
              />
            )}
          </Field>
          <FormMessage error={change.error} />
          <Button type="submit" variant="main" disabled={change.isPending}>
            {t("account.changePassword")}
          </Button>
        </form>
      )}
      {confirmDialog}
    </Dialog>
  );
}

function WaysToSignIn() {
  const { t } = useTranslation();
  const microsoft = useMethods().data?.microsoft;
  const [changing, setChanging] = useState(false);
  const [confirmed, confirmDialog] = useConfirmed();
  const link = useMutation({
    mutationFn: () => confirmed(() => call(api.POST("/me/microsoft-link"))),
    onSuccess: (answer) => window.location.assign(answer.address),
  });
  return (
    <Section title={t("account.ways")} text={t("account.waysText")}>
      {microsoft && (
        <Row title={t("account.microsoft")}>
          <Button onClick={() => link.mutate()} disabled={link.isPending}>
            {t("account.linkMicrosoft")}
          </Button>
        </Row>
      )}
      <FormMessage error={link.error} />
      <Row title={t("account.emailPassword")}>
        <Button onClick={() => setChanging(true)}>{t("account.changePassword")}</Button>
      </Row>
      <ChangePassword open={changing} onOpenChange={setChanging} />
      {confirmDialog}
    </Section>
  );
}

function SecondStep() {
  const { t } = useTranslation();
  const { day } = useDates();
  const factors = useMySecondFactors();
  const [adding, setAdding] = useState(false);
  const [confirmed, confirmDialog] = useConfirmed();
  const remove = useMutation({
    mutationFn: (factor: SecondFactor) =>
      confirmed(() =>
        call(api.DELETE("/me/second-factors/{factor_id}", { params: { path: { factor_id: factor.id } } })),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["me"] }),
  });
  const working = factors.data?.items.filter((f) => f.confirmed_at) ?? [];
  return (
    <Section title={t("account.secondStep")} text={t("account.secondStepText")}>
      {factors.isPending && <Loading rows={2} />}
      {factors.isError && <Failed error={factors.error} onRetry={() => void factors.refetch()} />}
      {factors.isSuccess && working.length === 0 && (
        <Row title={t("account.app")} detail={t("account.noApp")} />
      )}
      {working.map((f) => (
        <Row
          key={f.id}
          title={f.label}
          detail={f.confirmed_at ? t("account.appOnSince", { date: day(f.confirmed_at) }) : undefined}
        >
          <Button onClick={() => remove.mutate(f)} disabled={remove.isPending}>
            {t("account.removeApp")}
          </Button>
        </Row>
      ))}
      <FormMessage error={remove.error} />
      <div>
        <Button onClick={() => setAdding(true)}>{t("account.addApp")}</Button>
      </div>
      <Dialog
        open={adding}
        onOpenChange={setAdding}
        title={t("account.addApp")}
        description={t("setup.code.intro")}
      >
        {adding && (
          <AddApp
            label={t("account.appLabelDefault")}
            onDone={() => {
              setAdding(false);
              void queryClient.invalidateQueries({ queryKey: ["me"] });
            }}
          />
        )}
      </Dialog>
      {confirmDialog}
    </Section>
  );
}

function Devices() {
  const { t } = useTranslation();
  const { moment } = useDates();
  const sessions = useMySessions();
  const end = useMutation({
    mutationFn: (s: Session) =>
      call(api.DELETE("/me/sessions/{session_id}", { params: { path: { session_id: s.id } } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["me", "sessions"] }),
  });
  const everywhere = useMutation({
    mutationFn: () => call(api.DELETE("/me/sessions")),
    onSuccess: () => void signOut(),
  });
  const current = (s: Session) => s.current === true;
  return (
    <Section title={t("account.devices")} text={t("account.devicesText")}>
      {sessions.isPending && <Loading />}
      {sessions.isError && <Failed error={sessions.error} onRetry={() => void sessions.refetch()} />}
      {sessions.isSuccess && sessions.data.items.length === 0 && <Empty />}
      {sessions.isSuccess && sessions.data.items.length > 0 && (
        <DataTable
          caption={t("account.devices")}
          rows={sessions.data.items}
          rowKey={(s) => s.id}
          columns={[
            {
              key: "device",
              title: t("account.device"),
              cell: (s) => s.device_name ?? t("account.unknownDevice"),
            },
            {
              key: "method",
              title: t("account.signedInWith"),
              cell: (s) => t(`account.methods.${s.sign_in_method}`),
            },
            { key: "used", title: t("account.lastUsed"), cell: (s) => moment(s.last_used_at) },
          ]}
          actions={(s) =>
            current(s) ? (
              <span className="rounded-full bg-muted px-2 py-1 text-xs">{t("account.thisDevice")}</span>
            ) : (
              <Button onClick={() => end.mutate(s)} disabled={end.isPending}>
                {t("account.signOutDevice")}
              </Button>
            )
          }
        />
      )}
      <FormMessage error={end.error ?? everywhere.error} />
      <div>
        <Button onClick={() => everywhere.mutate()} disabled={everywhere.isPending}>
          {t("account.signOutEverywhere")}
        </Button>
      </div>
    </Section>
  );
}

export function AccountPage({ me }: { me: NonNullable<Me> }) {
  const { t } = useTranslation();
  return (
    <div className="grid gap-2">
      <h1 className="pb-4 text-2xl font-semibold tracking-tight">{t("account.title")}</h1>
      <AboutYou me={me} />
      <WaysToSignIn />
      <SecondStep />
      <Devices />
    </div>
  );
}
