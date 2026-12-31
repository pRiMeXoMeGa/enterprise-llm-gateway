import { useTranslation } from "react-i18next";
import { AuthHeading, AuthLayout } from "@/components/auth-layout";
import { Button } from "@/components/ui/button";
import { signOut, useKeepSignedIn } from "@/session";

/** For a person who has an account but belongs to no organization. */
export function WaitingPage() {
  useKeepSignedIn();
  const { t } = useTranslation();
  return (
    <AuthLayout>
      <AuthHeading title={t("waiting.title")}>{t("waiting.text")}</AuthHeading>
      <Button onClick={() => void signOut()}>{t("waiting.signOut")}</Button>
    </AuthLayout>
  );
}
