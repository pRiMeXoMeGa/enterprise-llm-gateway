import { useMutation, useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { ApiFailure, api, call } from "@/api/client";
import { queryClient, useRegion } from "@/api/queries";
import { AddApp } from "@/components/add-app";
import { AuthHeading, AuthLayout } from "@/components/auth-layout";
import { useConfirmed } from "@/components/confirm";
import { problems } from "@/components/forms";
import { FormMessage, Loading } from "@/components/states";
import { SetupSteps } from "@/components/steps";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { takeHashToken, useKeepSignedIn } from "@/session";

const SETUP_KEY = "llm-gateway-setup-link";

const person = z.object({
  display_name: z.string().trim().min(1, "common.required"),
  email: z.email("common.notEmail"),
  password: z.string().min(15, "common.passwordRules"), // a new account has no app yet
});
type Person = z.infer<typeof person>;

/** Step 1: the setup link printed by the server command becomes the first platform owner's account. */
export function SetupPage() {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const region = useRegion();
  const [token] = useState(() => {
    const fromLink = takeHashToken();
    if (fromLink) sessionStorage.setItem(SETUP_KEY, fromLink); // still there after a reload of this page
    return fromLink ?? sessionStorage.getItem(SETUP_KEY);
  });
  const opened = useQuery({
    queryKey: ["setup", token],
    queryFn: () => call(api.POST("/setup/open", { body: { token: token ?? "" } })),
    enabled: Boolean(token),
    staleTime: Number.POSITIVE_INFINITY,
  });
  const [values, setValues] = useState<Person>({ display_name: "", email: "", password: "" });
  const [found, setFound] = useState<Partial<Record<keyof Person, string>>>({});
  const create = useMutation({
    mutationFn: () => call(api.POST("/setup/owner", { body: { ...values, token: token ?? "" } })),
    onSuccess: async () => {
      sessionStorage.removeItem(SETUP_KEY);
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      await navigate({ to: "/setup/code" });
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const wrong = problems(person, values);
    setFound(wrong ?? {});
    if (!wrong) create.mutate();
  };
  const text = (key: string | undefined) => key && t(key as "common.required");
  const until = opened.data
    ? new Intl.DateTimeFormat(i18n.language, { timeStyle: "short" }).format(new Date(opened.data.expires_at))
    : "";
  return (
    <AuthLayout>
      <AuthHeading
        title={t("setup.account.title", { region: region ? t(`regions.${region}` as "regions.uae") : "" })}
      >
        {opened.data ? t("setup.account.intro", { time: until }) : undefined}
      </AuthHeading>
      <SetupSteps current="account" />
      {!token && <FormMessage error={new ApiFailure(400, "link_not_valid")} />}
      {opened.isPending && token && <Loading rows={2} />}
      {opened.isError && <FormMessage error={opened.error} />}
      {opened.isSuccess && (
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <Field label={t("common.name")} error={text(found.display_name)}>
            {(control) => (
              <Input
                {...control}
                autoComplete="name"
                value={values.display_name}
                onChange={(e) => setValues({ ...values, display_name: e.target.value })}
              />
            )}
          </Field>
          <Field label={t("common.email")} error={text(found.email)}>
            {(control) => (
              <Input
                {...control}
                type="email"
                autoComplete="email"
                value={values.email}
                onChange={(e) => setValues({ ...values, email: e.target.value })}
              />
            )}
          </Field>
          <Field label={t("common.password")} error={text(found.password)} hint={t("common.passwordRules")}>
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="new-password"
                value={values.password}
                onChange={(e) => setValues({ ...values, password: e.target.value })}
              />
            )}
          </Field>
          <FormMessage error={create.error} />
          <Button type="submit" variant="main" disabled={create.isPending}>
            {t("setup.account.submit")}
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}

/** Step 2: the owner's authenticator app, and the recovery codes. */
export function SetupCodePage() {
  useKeepSignedIn();
  const { t } = useTranslation();
  const navigate = useNavigate();
  return (
    <AuthLayout>
      <AuthHeading title={t("setup.code.title")}>{t("setup.code.intro")}</AuthHeading>
      <SetupSteps current="code" />
      <AddApp label={t("account.appLabelDefault")} onDone={() => void navigate({ to: "/setup/emergency" })} />
    </AuthLayout>
  );
}

const helper = z.object({
  display_name: z.string().trim().min(1, "common.required"),
  email: z.email("common.notEmail"),
});
type Helper = z.infer<typeof helper>;

/** Step 3: a second platform owner, kept by another person. Setup is finished after this. */
export function SetupEmergencyPage() {
  useKeepSignedIn();
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [confirmed, confirmDialog] = useConfirmed();
  const [values, setValues] = useState<Helper>({ display_name: "", email: "" });
  const [found, setFound] = useState<Partial<Record<keyof Helper, string>>>({});
  const invite = useMutation({
    mutationFn: () => confirmed(() => call(api.POST("/setup/emergency-account", { body: values }))),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["me"] }),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const wrong = problems(helper, values);
    setFound(wrong ?? {});
    if (!wrong) invite.mutate();
  };
  const text = (key: string | undefined) => key && t(key as "common.required");
  if (invite.isSuccess) {
    return (
      <AuthLayout>
        <AuthHeading title={t("setup.emergency.sentTitle")}>
          {t("setup.emergency.sentText", { email: values.email })}
        </AuthHeading>
        <Button variant="main" onClick={() => void navigate({ to: "/" })}>
          {t("setup.emergency.start")}
        </Button>
      </AuthLayout>
    );
  }
  return (
    <AuthLayout>
      <AuthHeading title={t("setup.emergency.title")}>{t("setup.emergency.intro")}</AuthHeading>
      <SetupSteps current="emergency" />
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <Field label={t("setup.emergency.displayName")} error={text(found.display_name)}>
          {(control) => (
            <Input
              {...control}
              value={values.display_name}
              onChange={(e) => setValues({ ...values, display_name: e.target.value })}
            />
          )}
        </Field>
        <Field label={t("setup.emergency.email")} error={text(found.email)} hint={t("setup.emergency.hint")}>
          {(control) => (
            <Input
              {...control}
              type="email"
              value={values.email}
              onChange={(e) => setValues({ ...values, email: e.target.value })}
            />
          )}
        </Field>
        <FormMessage
          error={
            invite.error instanceof ApiFailure && invite.error.code === "confirm_it_is_you"
              ? null
              : invite.error
          }
        />
        <Button type="submit" variant="main" disabled={invite.isPending}>
          {t("setup.emergency.submit")}
        </Button>
        <p className="text-sm text-muted-foreground">{t("setup.emergency.note")}</p>
      </form>
      {confirmDialog}
    </AuthLayout>
  );
}

/** A member whose organization asks for a second step adds an app before anything else. */
export function ProtectAccountPage() {
  useKeepSignedIn();
  const { t } = useTranslation();
  const navigate = useNavigate();
  return (
    <AuthLayout>
      <AuthHeading title={t("protect.title")}>{t("protect.intro")}</AuthHeading>
      <AddApp label={t("account.appLabelDefault")} onDone={() => void navigate({ to: "/" })} />
    </AuthLayout>
  );
}
