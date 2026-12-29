import { useTranslation } from "react-i18next";

export function App() {
  const { t } = useTranslation();
  return (
    <main className="start">
      <h1>{t("start.title")}</h1>
      <p>{t("start.status")}</p>
      <p className="quiet">{t("start.next")}</p>
    </main>
  );
}
