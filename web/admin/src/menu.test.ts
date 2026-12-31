import { describe, expect, it } from "vitest";
import { allowedMenu } from "./menu";

const keys = (whole: string[], anywhere: string[]) =>
  allowedMenu(new Set(whole), new Set([...whole, ...anywhere])).flatMap((s) => s.items.map((i) => i.key));

describe("the menu shows only what a person may use", () => {
  it("opens People, Audit log and Settings only with a role for the whole organization", () => {
    // A project admin holds members.read and settings.read, but for one project only.
    const project = ["members.read", "projects.read", "audit.read", "settings.read"];
    expect(keys([], project)).toContain("projects");
    expect(keys([], project)).not.toContain("people");
    expect(keys([], project)).not.toContain("audit");
    expect(keys([], project)).not.toContain("settings");
    expect(keys(project, [])).toEqual(expect.arrayContaining(["people", "projects", "audit", "settings"]));
  });

  it("opens Models for those who read models or provider accounts", () => {
    expect(keys(["providers.read"], [])).toContain("models");
    expect(keys(["models.read"], [])).toContain("models");
    expect(keys(["usage.read"], [])).not.toContain("models");
  });

  it("shows nothing for no permission", () => {
    expect(keys([], [])).toEqual([]);
  });
});
