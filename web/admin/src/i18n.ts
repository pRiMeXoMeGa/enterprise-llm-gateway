import i18next from "i18next";
import { initReactI18next } from "react-i18next";
import en from "./locales/en.json";

// English first. Another language is one more file in locales/, see docs/architecture/languages.md.
export const LANGUAGES = ["en"] as const;
export type Language = (typeof LANGUAGES)[number];

// A made-up language written from right to left, so every page can be checked turned around before Arabic exists.
// It is English wrapped in right-to-left marks, made from the English file, so it never misses a text. It is not
// offered in the account settings; ?lang=ar-XB in the address switches to it.
export const TEST_RTL = "ar-XB";

type Texts = { [key: string]: string | Texts };

export function rightToLeft(texts: Texts): Texts {
  return Object.fromEntries(
    Object.entries(texts).map(([key, value]) => [
      key,
      typeof value === "string" ? `\u202b${value}\u202c` : rightToLeft(value),
    ]),
  );
}

export const i18n = i18next.createInstance();

void i18n.use(initReactI18next).init({
  lng: "en",
  fallbackLng: "en",
  resources: { en: { translation: en }, [TEST_RTL]: { translation: rightToLeft(en) } },
  interpolation: { escapeValue: false },
  initAsync: false,
  returnNull: false,
});

/** Shows the website in a language, and turns the page around for languages written from right to left. */
export function useLanguage(language: string | null | undefined): void {
  const known = language && (LANGUAGES as readonly string[]).includes(language) ? language : "en";
  const chosen = new URLSearchParams(window.location.search).get("lang") === TEST_RTL ? TEST_RTL : known;
  if (i18n.language !== chosen) void i18n.changeLanguage(chosen);
  document.documentElement.lang = chosen;
  document.documentElement.dir = i18n.dir(chosen);
}
