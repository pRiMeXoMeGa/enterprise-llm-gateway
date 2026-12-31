import { useTranslation } from "react-i18next";

/** Dates and times in the person's language. */
export function useDates() {
  const { i18n } = useTranslation();
  const day = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium" });
  const moment = new Intl.DateTimeFormat(i18n.language, { dateStyle: "medium", timeStyle: "short" });
  const clock = new Intl.DateTimeFormat(i18n.language, { timeStyle: "medium" });
  return {
    day: (iso: string) => day.format(new Date(iso)),
    moment: (iso: string) => moment.format(new Date(iso)),
    clock: (iso: string) => clock.format(new Date(iso)),
  };
}

/** A day as YYYY-MM-DD on the person's own clock, `plus` whole days later: what a date field shows. */
export function localDay(from: Date, plus = 0): string {
  const at = new Date(from.getFullYear(), from.getMonth(), from.getDate() + plus);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())}`;
}
