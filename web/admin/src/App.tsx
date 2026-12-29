import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

export type StandIn = "test_model" | "local_mailbox" | "local_secret_store";

/** Asks Control which built-in stand-ins this copy still uses. Null until the answer arrives. */
export function useStandIns(): StandIn[] | null {
  const [standIns, setStandIns] = useState<StandIn[] | null>(null);
  useEffect(() => {
    fetch("/api/v1/stand-ins")
      .then((r) => (r.ok ? r.json() : { stand_ins: [] }))
      .then((body: { stand_ins: StandIn[] }) => setStandIns(body.stand_ins))
      .catch(() => setStandIns([]));
  }, []);
  return standIns;
}

function TrialNotice({ standIns }: { standIns: StandIn[] }) {
  const { t } = useTranslation();
  return (
    <aside className="trial" aria-labelledby="trial-title">
      <h2 id="trial-title">{t("trial.title")}</h2>
      <p>{t("trial.intro")}</p>
      <ul>
        {standIns.map((s) => (
          <li key={s}>{t(`trial.${s}`)}</li>
        ))}
      </ul>
    </aside>
  );
}

export function App({ standIns }: { standIns: StandIn[] | null }) {
  const { t } = useTranslation();
  return (
    <main className="start">
      {standIns && standIns.length > 0 && <TrialNotice standIns={standIns} />}
      <h1>{t("start.title")}</h1>
      <p>{t("start.status")}</p>
      <p className="quiet">{t("start.next")}</p>
    </main>
  );
}

export function Root() {
  return <App standIns={useStandIns()} />;
}
