import { describe, expect, it } from "vitest";
import { budgetUsed, isMoney } from "./money";

describe("budget used: money spent ÷ budget (docs/dashboard-formulas.md)", () => {
  it("is exact, in tenths of a percent, without floating point", () => {
    expect(budgetUsed("562.00", "1000.00")).toBe("56.2");
    expect(budgetUsed("0.1", "0.3")).toBe("33.3");
    expect(budgetUsed("170", "250")).toBe("68.0");
    expect(budgetUsed("0.00", "500")).toBe("0.0");
  });

  it("rounds half up and may pass 100", () => {
    expect(budgetUsed("1", "3")).toBe("33.3");
    expect(budgetUsed("2", "3")).toBe("66.7");
    expect(budgetUsed("0.0005", "1")).toBe("0.1");
    expect(budgetUsed("612.40", "500")).toBe("122.5");
  });

  it("has no value without a budget", () => {
    expect(budgetUsed("12.00", null)).toBeNull();
    expect(budgetUsed("12.00", "0")).toBeNull();
  });
});

describe("an amount typed in a form", () => {
  it("is a decimal with at most two places", () => {
    expect(isMoney("500")).toBe(true);
    expect(isMoney("500.50")).toBe(true);
    expect(isMoney("500.505")).toBe(false);
    expect(isMoney("-5")).toBe(false);
    expect(isMoney("1e3")).toBe(false);
    expect(isMoney("")).toBe(false);
  });
});
