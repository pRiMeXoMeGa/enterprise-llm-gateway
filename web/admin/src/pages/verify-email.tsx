import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { ApiFailure, api, call } from "@/api/client";
import { AuthHeading, AuthLayout } from "@/components/auth-layout";
import { FormMessage, Loading } from "@/components/states";
import { buttonStyles } from "@/components/ui/button";
import { takeHashToken } from "@/session";

export function VerifyEmailPage() {
  const { t } = useTranslation();
  const token = useRef<string | null | undefined>(undefined);
  const verify = useMutation({
    mutationFn: (value: string) => call(api.POST("/auth/verify-email", { body: { token: value } })),
  });
  useEffect(() => {
    if (token.current !== undefined) return;
    token.current = takeHashToken();
    if (token.current) verify.mutate(token.current);
  }, [verify]);
  const missing = token.current === null;
  return (
    <AuthLayout>
      {verify.isSuccess ? (
        <>
          <AuthHeading title={t("verifyEmail.doneTitle")}>{t("verifyEmail.doneText")}</AuthHeading>
          <Link to="/sign-in" className={buttonStyles({ variant: "main" })}>
            {t("verifyEmail.signIn")}
          </Link>
        </>
      ) : (
        <>
          <AuthHeading title={t("verifyEmail.title")} />
          {verify.isPending && <Loading rows={1} />}
          <FormMessage error={missing ? new ApiFailure(400, "link_not_valid") : verify.error} />
        </>
      )}
    </AuthLayout>
  );
}
