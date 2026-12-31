import { describe, expect, it } from "vitest";
import { changedMeanwhile, onlyChanged } from "./changes";

describe("what someone else changed", () => {
  const read = { name: "Northwind", language: "en", second: false, kept: 24 };

  it("names each field that differs between the version read and the newest", () => {
    const newest = { ...read, name: "Northwind Trading", second: true };
    expect(changedMeanwhile(read, newest, ["name", "language", "second"])).toEqual([
      { field: "name", before: "Northwind", after: "Northwind Trading" },
      { field: "second", before: false, after: true },
    ]);
  });

  it("looks only at the fields the form shows", () => {
    expect(changedMeanwhile(read, { ...read, kept: 12 }, ["name", "language"])).toEqual([]);
  });

  it("compares lists and objects by value", () => {
    const a = { routes: ["chat", "search"] };
    expect(changedMeanwhile(a, { routes: ["chat", "search"] }, ["routes"])).toEqual([]);
    expect(changedMeanwhile(a, { routes: ["chat"] }, ["routes"])).toHaveLength(1);
  });
});

describe("what a change sends", () => {
  it("sends only the fields that differ from the version read", () => {
    const read = { name: "Northwind", language: "en", second: false };
    expect(onlyChanged(read, { ...read, name: "Northwind Trading" })).toEqual({ name: "Northwind Trading" });
    expect(onlyChanged(read, { ...read })).toEqual({});
  });
});
