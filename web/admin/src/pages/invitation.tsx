import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { ApiFailure, api, call } from "@/api/client";
import { queryClient, useMe } from "@/api/queries";
import { AuthHeading, AuthLayout } from "@/components/auth-layout";
import { FormMessage, Loading } from "@/components/states";
import { buttonStyles } from "@/components/ui/button";
import { takeHashToken, waitingInvitation } from "@/session";

/** The link in an invitation email. Signed in, the person joins at once; otherwise the link waits in this tab. */
export function InvitationPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const me = useMe();
  const token = useRef<string | null>(null);
  token.current ??= takeHashToken() ?? waitingInvitation.get();
  const accept = useMutation({
    mutationFn: (value: string) => call(api.POST("/me/invitations/accept", { body: { token: value } })),
    onSuccess: async (joined) => {
      waitingInvitation.clear();
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      await navigate({ to: "/organizations/$org", params: { org: joined.organization_id } });
    },
  });
  const signedIn = Boolean(me.data);
  useEffect(() => {
    if (!token.current) return;
    if (signedIn && accept.isIdle) accept.mutate(token.current);
    else if (me.isSuccess && !signedIn) waitingInvitation.set(token.current);
  }, [signedIn, me.isSuccess, accept]);

  if (me.isPending || accept.isPending) {
    return (
      <AuthLayout>
        <AuthHeading title={t("invitation.accepting")} />
        <Loading rows={1} />
      </AuthLayout>
    );
  }
  return (
    <AuthLayout>
      <AuthHeading title={t("invitation.title")}>{t("invitation.text")}</AuthHeading>
      <FormMessage error={token.current ? accept.error : new ApiFailure(400, "link_not_valid")} />
      {token.current && !signedIn && (
        <div className="grid gap-2">
          <Link to="/sign-in" className={buttonStyles({ variant: "main" })}>
            {t("invitation.signIn")}
          </Link>
          <Link to="/sign-up" className={buttonStyles()}>
            {t("invitation.signUp")}
          </Link>
        </div>
      )}
    </AuthLayout>
  );
}
