import { useMutation } from "@tanstack/react-query";
import { Check, Copy, Printer } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call } from "@/api/client";
import { queryClient } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useConfirmed } from "./confirm";
import { CODE } from "./forms";
import { QrCode } from "./qr-code";
import { Failed, FormMessage, Loading } from "./states";

/** The secret from the app's setup address, in groups of four so it is easy to type. */
export function appKey(setupAddress: string): string {
  const secret = new URL(setupAddress).searchParams.get("secret") ?? "";
  return secret.match(/.{1,4}/g)?.join(" ") ?? secret;
}

type Added = { id: string; setup_address: string; recovery_codes: string[] };

/** Adds an authenticator app: shows its key, checks a first code, then shows the recovery codes once.
 * Someone who has an app already confirms it is them first. */
export function AddApp({ label, onDone }: { label: string; onDone: () => void }) {
  const [confirmed, confirmDialog] = useConfirmed();
  return (
    <>
      <AddAppSteps label={label} onDone={onDone} confirmed={confirmed} />
      {confirmDialog}
    </>
  );
}

function AddAppSteps({
  label,
  onDone,
  confirmed,
}: {
  label: string;
  onDone: () => void;
  confirmed: ReturnType<typeof useConfirmed>[0];
}) {
  const { t } = useTranslation();
  const [code, setCode] = useState("");
  const [problem, setProblem] = useState<string>();
  const [codes, setCodes] = useState<string[] | null>(null);
  const [copied, setCopied] = useState(false);
  const started = useRef(false);

  const add = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(api.POST("/me/second-factors", { body: { kind: "authenticator", label } })),
      ) as Promise<Added>,
  });
  useEffect(() => {
    if (started.current) return; // once, also when React checks the page twice while building
    started.current = true;
    add.mutate();
  }, [add]);

  const confirm = useMutation({
    mutationFn: (added: Added) =>
      call(
        api.POST("/me/second-factors/{factor_id}/confirm", {
          params: { path: { factor_id: added.id } },
          body: { code: code.trim() },
        }),
      ),
    onSuccess: async (_, added) => {
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      if (added.recovery_codes.length > 0) setCodes(added.recovery_codes);
      else onDone();
    },
  });

  if (add.isPending || add.isIdle) return <Loading rows={2} />;
  if (add.isError) return <Failed error={add.error} onRetry={() => add.mutate()} />;
  const added = add.data;

  if (codes) {
    return (
      <section aria-labelledby="codes-title" className="grid gap-4">
        <h2 id="codes-title" className="text-lg font-semibold">
          {t("setup.recovery.title")}
        </h2>
        <p className="text-sm text-muted-foreground">{t("setup.recovery.intro")}</p>
        <ol className="grid grid-cols-2 gap-2 rounded-lg bg-muted p-4 font-mono text-sm" dir="ltr">
          {codes.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ol>
        <div className="flex flex-wrap gap-2">
          <Button
            onClick={() =>
              void navigator.clipboard.writeText(codes.join("\n")).then(
                () => setCopied(true),
                () => setCopied(false),
              )
            }
          >
            {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
            {copied ? t("setup.recovery.copied") : t("setup.recovery.copy")}
          </Button>
          <Button onClick={() => window.print()}>
            <Printer aria-hidden />
            {t("setup.recovery.print")}
          </Button>
        </div>
        <Button variant="main" onClick={onDone}>
          {t("setup.recovery.kept")}
        </Button>
      </section>
    );
  }

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!CODE.test(code.trim())) {
      setProblem(t("common.codeShape"));
      return;
    }
    setProblem(undefined);
    confirm.mutate(added);
  };

  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <div className="flex justify-center">
        <QrCode text={added.setup_address} label={t("setup.code.qr")} />
      </div>
      <div className="grid gap-1.5">
        <p className="text-sm font-medium">{t("setup.code.key")}</p>
        <p
          className="rounded-lg bg-muted p-4 text-center font-mono tracking-wider"
          dir="ltr"
          data-testid="app-key"
        >
          {appKey(added.setup_address)}
        </p>
        <a href={added.setup_address} className="text-sm text-link underline underline-offset-4">
          {t("setup.code.openApp")}
        </a>
      </div>
      <Field label={t("setup.code.code")} error={problem}>
        {(control) => (
          <Input
            {...control}
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        )}
      </Field>
      <FormMessage error={confirm.error} />
      <Button type="submit" variant="main" disabled={confirm.isPending}>
        {t("common.continue")}
      </Button>
      <p className="text-sm text-muted-foreground">{t("setup.code.next")}</p>
    </form>
  );
}
