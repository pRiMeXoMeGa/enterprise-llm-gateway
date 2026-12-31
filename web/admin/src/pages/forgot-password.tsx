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

const form = z.object({ email: z.email("common.notEmail") });

export function ForgotPasswordPage() {
  const { t } = useTranslation();
  const [email, setEmail] = useState("");
  const [problem, setProblem] = useState<string>();
  const send = useMutation({
    mutationFn: () => call(api.POST("/auth/password/forgot", { body: { email } })),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const wrong = problems(form, { email });
    setProblem(wrong?.email);
    if (!wrong) send.mutate();
  };
  // The answer is the same whether or not the address has an account.
  return (
    <AuthLayout>
      {send.isSuccess ? (
        <AuthHeading title={t("forgot.sentTitle")}>{t("forgot.sentText")}</AuthHeading>
      ) : (
        <>
          <AuthHeading title={t("forgot.title")}>{t("forgot.intro")}</AuthHeading>
          <form onSubmit={submit} className="grid gap-4" noValidate>
            <Field label={t("common.email")} error={problem && t(problem as "common.notEmail")}>
              {(control) => (
                <Input
                  {...control}
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              )}
            </Field>
            <FormMessage error={send.error} />
            <Button type="submit" variant="main" disabled={send.isPending}>
              {t("forgot.submit")}
            </Button>
          </form>
        </>
      )}
      <Link to="/sign-in" className="text-sm text-link underline underline-offset-4">
        {t("forgot.back")}
      </Link>
    </AuthLayout>
  );
}
