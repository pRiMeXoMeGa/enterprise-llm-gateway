import { describe, expect, it } from "vitest";
import { localDay } from "./dates";

describe("localDay", () => {
  it("is the day on the person's own clock, also just after midnight", () => {
    expect(localDay(new Date(2026, 0, 1, 0, 30))).toBe("2026-01-01");
    expect(localDay(new Date(2026, 11, 31, 23, 59))).toBe("2026-12-31");
  });
  it("adds whole days", () => {
    expect(localDay(new Date(2026, 11, 31, 0, 30), 29)).toBe("2027-01-29");
  });
});
