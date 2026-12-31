import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { ApiFailure, api, call } from "@/api/client";
import { queryClient, useMethods } from "@/api/queries";
import { AuthHeading, AuthLayout } from "@/components/auth-layout";
import { problems } from "@/components/forms";
import { FormMessage } from "@/components/states";
import { Button, buttonStyles } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { safeReturn, waitingInvitation } from "@/session";

const form = z.object({
  email: z.email("common.notEmail"),
  password: z.string().min(1, "common.required"),
});

/** After sign-in: an invitation that waited in this tab is accepted first, then the page the person wanted. */
export async function afterSignIn(returnTo: string | undefined, go: (to: string) => void): Promise<void> {
  await queryClient.invalidateQueries({ queryKey: ["me"] });
  const invitation = waitingInvitation.get();
  if (invitation) {
    waitingInvitation.clear();
    const joined = await call(api.POST("/me/invitations/accept", { body: { token: invitation } })).catch(
      () => null,
    );
    if (joined) {
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      go(`/organizations/${joined.organization_id}`);
      return;
    }
  }
  go(safeReturn(returnTo));
}

export function SignInPage({ returnTo }: { returnTo?: string | undefined }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const methods = useMethods().data;
  const [values, setValues] = useState({ email: "", password: "" });
  const [found, setFound] = useState<Partial<Record<"email" | "password", string>>>({});
  const fromMicrosoft = new URLSearchParams(window.location.hash.slice(1)).get("error");
  const signIn = useMutation({
    mutationFn: () => call(api.POST("/auth/sign-in", { body: values })),
    onSuccess: async (answer) => {
      const back = returnTo ? { return_to: returnTo } : {};
      if (answer.status === "second_factor_needed")
        await navigate({ to: "/sign-in/second-step", search: back });
      else await afterSignIn(returnTo, (to) => void navigate({ to }));
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const wrong = problems(form, values);
    setFound(wrong ?? {});
    if (!wrong) signIn.mutate();
  };
  const microsoft = `/api/v1/auth/microsoft/start?return_to=${encodeURIComponent(safeReturn(returnTo))}`;
  return (
    <AuthLayout>
      <AuthHeading title={t("signIn.title")}>{t("signIn.intro")}</AuthHeading>
      {fromMicrosoft && <FormMessage error={new ApiFailure(400, fromMicrosoft)} />}
      {methods?.microsoft && (
        <>
          <a href={microsoft} className={buttonStyles({ variant: "main" })}>
            {t("signIn.microsoft")}
          </a>
          <div className="flex items-center gap-3 text-sm text-muted-foreground" aria-hidden>
            <span className="h-px flex-1 bg-border" />
            {t("common.or")}
            <span className="h-px flex-1 bg-border" />
          </div>
        </>
      )}
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <Field label={t("common.email")} error={found.email && t(found.email as "common.notEmail")}>
          {(control) => (
            <Input
              {...control}
              type="email"
              autoComplete="username"
              value={values.email}
              onChange={(e) => setValues({ ...values, email: e.target.value })}
            />
          )}
        </Field>
        <Field label={t("common.password")} error={found.password && t(found.password as "common.required")}>
          {(control) => (
            <Input
              {...control}
              type="password"
              autoComplete="current-password"
              value={values.password}
              onChange={(e) => setValues({ ...values, password: e.target.value })}
            />
          )}
        </Field>
        <FormMessage error={signIn.error} />
        <Button type="submit" variant={methods?.microsoft ? "quiet" : "main"} disabled={signIn.isPending}>
          {t("signIn.submit")}
        </Button>
      </form>
      <div className="flex flex-wrap justify-between gap-2 text-sm">
        <Link to="/sign-up" className="text-link underline underline-offset-4">
          {t("signIn.createAccount")}
        </Link>
        <Link to="/forgot-password" className="text-link underline underline-offset-4">
          {t("signIn.forgot")}
        </Link>
      </div>
    </AuthLayout>
  );
}
