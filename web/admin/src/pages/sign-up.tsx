import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { api, call } from "@/api/client";
import { AuthHeading, AuthLayout } from "@/components/auth-layout";
import { problems } from "@/components/forms";
import { FormMessage } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { waitingInvitation } from "@/session";

const form = z.object({
  display_name: z.string().trim().min(1, "common.required"),
  email: z.email("common.notEmail"),
  password: z.string().min(15, "common.passwordRules"), // a new account has no app yet
});
type Values = z.infer<typeof form>;

export function SignUpPage() {
  const { t } = useTranslation();
  const invitation = waitingInvitation.get();
  const [values, setValues] = useState<Values>({ display_name: "", email: "", password: "" });
  const [found, setFound] = useState<Partial<Record<keyof Values, string>>>({});
  const signUp = useMutation({
    mutationFn: () =>
      call(
        api.POST("/auth/sign-up", {
          body: invitation ? { ...values, invitation_token: invitation } : values,
        }),
      ),
    onSuccess: () => waitingInvitation.clear(), // confirming the address accepts the invitation
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const wrong = problems(form, values);
    setFound(wrong ?? {});
    if (!wrong) signUp.mutate();
  };
  if (signUp.isSuccess) {
    return (
      <AuthLayout>
        <AuthHeading title={t("signUp.sentTitle")}>{t("signUp.sentText")}</AuthHeading>
      </AuthLayout>
    );
  }
  const text = (key: string | undefined) => key && t(key as "common.required");
  return (
    <AuthLayout>
      <AuthHeading title={t("signUp.title")}>
        {invitation ? t("signUp.withInvitation") : t("signUp.intro")}
      </AuthHeading>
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
        <FormMessage error={signUp.error} />
        <Button type="submit" variant="main" disabled={signUp.isPending}>
          {t("signUp.submit")}
        </Button>
      </form>
      <Link to="/sign-in" className="text-sm text-link underline underline-offset-4">
        {t("signUp.haveAccount")}
      </Link>
    </AuthLayout>
  );
}
