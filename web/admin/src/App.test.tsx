import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { i18n } from "./i18n";
import en from "./locales/en.json";

describe("the start page", () => {
  it("shows its words from the language file", () => {
    const html = renderToString(<App />);
    expect(html).toContain(en.start.title);
    expect(html).toContain(en.start.status);
  });

  it("has no words of its own in the page code", () => {
    const html = renderToString(<App />).replace(/<[^>]+>/g, " ");
    const words = Object.values(en.start).join(" ");
    for (const word of html.split(/\s+/).filter(Boolean)) {
      expect(words).toContain(word);
    }
  });

  it("turns around for languages written from right to left", () => {
    expect(i18n.dir("en")).toBe("ltr");
    expect(i18n.dir("ar")).toBe("rtl");
  });
});
