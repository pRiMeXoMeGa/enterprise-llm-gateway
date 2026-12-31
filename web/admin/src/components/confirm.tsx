import { useMutation } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiFailure, api, call } from "@/api/client";
import { useMethods } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { FormMessage } from "./states";

/** Runs a change; when the API asks for a fresh code first (confirm_it_is_you), asks for it and runs it again. */
export function useConfirmed(): [<T>(change: () => Promise<T>) => Promise<T>, ReactNode] {
  const { t } = useTranslation();
  const microsoft = useMethods().data?.microsoft;
  const [open, setOpen] = useState(false);
  const [code, setCode] = useState("");
  const waiting = useRef<{
    retry: () => Promise<unknown>;
    resolve: (v: unknown) => void;
    reject: (e: unknown) => void;
  }>(null);
  const confirm = useMutation({
    mutationFn: () => call(api.POST("/me/confirm", { body: { code: code.trim() } })),
    onSuccess: async () => {
      const w = waiting.current;
      setOpen(false);
      setCode("");
      if (w) await w.retry().then(w.resolve, w.reject);
    },
  });

  function run<T>(change: () => Promise<T>): Promise<T> {
    return change().catch((e: unknown) => {
      if (!(e instanceof ApiFailure && e.code === "confirm_it_is_you")) throw e;
      return new Promise<T>((resolve, reject) => {
        waiting.current = { retry: change, resolve: resolve as (v: unknown) => void, reject };
        confirm.reset();
        setOpen(true);
      });
    });
  }

  const submit = (e: FormEvent) => {
    e.preventDefault();
    confirm.mutate();
  };

  const dialog = (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) waiting.current?.reject(new ApiFailure(403, "confirm_it_is_you"));
      }}
      title={t("account.confirmTitle")}
      description={t("account.confirmText")}
    >
      <form onSubmit={submit} className="grid gap-4">
        <Field label={t("secondStep.code")}>
          {(control) => (
            <Input
              {...control}
              inputMode="numeric"
              autoComplete="one-time-code"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              required
            />
          )}
        </Field>
        <FormMessage error={confirm.error} />
        <Button type="submit" variant="main" disabled={confirm.isPending}>
          {t("common.continue")}
        </Button>
        {microsoft && (
          // Someone whose second step is Microsoft's confirms by signing in with it again.
          <a
            href={`/api/v1/auth/microsoft/start?return_to=${encodeURIComponent(window.location.pathname)}`}
            className="text-sm text-link underline underline-offset-4"
          >
            {t("account.confirmMicrosoft")}
          </a>
        )}
      </form>
    </Dialog>
  );
  return [run, dialog];
}
