import "i18next";
import type en from "./locales/en.json";

// Every text name is checked against the English file: a misspelled name stops the build.
declare module "i18next" {
  interface CustomTypeOptions {
    defaultNS: "translation";
    resources: { translation: typeof en };
    returnNull: false;
  }
}
