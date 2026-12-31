import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiFailure, api, call } from "@/api/client";
import { AuthHeading, AuthLayout } from "@/components/auth-layout";
import { FormMessage } from "@/components/states";
import { Button, buttonStyles } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { takeHashToken } from "@/session";

/** From a reset link, or the link a new emergency account gets to choose its first password. */
export function NewPasswordPage({ first }: { first: boolean }) {
  const { t } = useTranslation();
  const [token] = useState(takeHashToken);
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<string>();
  const save = useMutation({
    mutationFn: () => call(api.POST("/auth/password/reset", { body: { token: token ?? "", password } })),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password.length < 8) {
      setProblem(t("common.passwordRules"));
      return;
    }
    setProblem(undefined);
    save.mutate();
  };
  if (save.isSuccess) {
    return (
      <AuthLayout>
        <AuthHeading title={t("newPassword.doneTitle")}>{t("newPassword.doneText")}</AuthHeading>
        <Link to="/sign-in" className={buttonStyles({ variant: "main" })}>
          {t("newPassword.signIn")}
        </Link>
      </AuthLayout>
    );
  }
  return (
    <AuthLayout>
      <AuthHeading title={first ? t("newPassword.chooseTitle") : t("newPassword.title")}>
        {first ? t("newPassword.chooseIntro") : t("newPassword.intro")}
      </AuthHeading>
      {token ? (
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <Field label={t("newPassword.password")} error={problem} hint={t("common.passwordRules")}>
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            )}
          </Field>
          <FormMessage error={save.error} />
          <Button type="submit" variant="main" disabled={save.isPending}>
            {t("newPassword.submit")}
          </Button>
        </form>
      ) : (
        <FormMessage error={new ApiFailure(400, "link_not_valid")} />
      )}
    </AuthLayout>
  );
}
