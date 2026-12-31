import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiFailure, api, call } from "@/api/client";
import { AuthHeading, AuthLayout } from "@/components/auth-layout";
import { CODE } from "@/components/forms";
import { FormMessage } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { afterSignIn } from "./sign-in";

export function SecondStepPage({ returnTo }: { returnTo?: string | undefined }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [code, setCode] = useState("");
  const [problem, setProblem] = useState<string>();
  const finish = useMutation({
    mutationFn: () => call(api.POST("/auth/second-factor", { body: { code: code.trim() } })),
    onSuccess: () => afterSignIn(returnTo, (to) => void navigate({ to })),
  });
  const expired = finish.error instanceof ApiFailure && finish.error.code === "second_step_expired";
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!CODE.test(code.trim())) {
      setProblem(t("common.codeShape"));
      return;
    }
    setProblem(undefined);
    finish.mutate();
  };
  return (
    <AuthLayout>
      <AuthHeading title={t("secondStep.title")}>{t("secondStep.intro")}</AuthHeading>
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <Field label={t("secondStep.code")} error={problem} hint={t("secondStep.recoveryHint")}>
          {(control) => (
            <Input
              {...control}
              inputMode="numeric"
              autoComplete="one-time-code"
              autoFocus
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          )}
        </Field>
        <FormMessage error={finish.error} />
        <Button type="submit" variant="main" disabled={finish.isPending || expired}>
          {t("common.continue")}
        </Button>
      </form>
      <Link to="/sign-in" className="text-sm text-link underline underline-offset-4">
        {t("secondStep.startAgain")}
      </Link>
    </AuthLayout>
  );
}
