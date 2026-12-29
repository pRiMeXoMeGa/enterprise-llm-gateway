import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import { i18n } from "./i18n";
import en from "./locales/en.json";

const everyWord = [...Object.values(en.start), ...Object.values(en.trial)].join(" ");

describe("the start page", () => {
  it("shows its words from the language file", () => {
    const html = renderToString(<App standIns={[]} />);
    expect(html).toContain(en.start.title);
    expect(html).toContain(en.start.status);
  });

  it("has no words of its own in the page code", () => {
    const html = renderToString(<App standIns={["test_model", "local_mailbox", "local_secret_store"]} />);
    for (const word of html
      .replace(/<[^>]+>/g, " ")
      .split(/\s+/)
      .filter(Boolean)) {
      expect(everyWord).toContain(word);
    }
  });

  it("turns around for languages written from right to left", () => {
    expect(i18n.dir("en")).toBe("ltr");
    expect(i18n.dir("ar")).toBe("rtl");
  });
});

describe("the trial notice", () => {
  it("names each stand-in that is still in use", () => {
    const html = renderToString(<App standIns={["test_model", "local_mailbox"]} />);
    expect(html).toContain(en.trial.title);
    expect(html).toContain(en.trial.test_model);
    expect(html).toContain(en.trial.local_mailbox);
    expect(html).not.toContain(en.trial.local_secret_store);
  });

  it("is gone once every stand-in is replaced", () => {
    expect(renderToString(<App standIns={[]} />)).not.toContain(en.trial.title);
  });

  it("is not shown while the answer is still on its way", () => {
    expect(renderToString(<App standIns={null} />)).not.toContain(en.trial.title);
  });
});
