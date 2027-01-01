import { describe, expect, it } from "vitest";
import {
  dollars,
  inForce,
  latestPerAbility,
  modelState,
  priceFor,
  priceLines,
  priceText,
} from "./model-state";

const deployment = { status: "waiting", has_price: false };

describe("modelState", () => {
  it("says why a model is not in use yet", () => {
    expect(modelState(deployment, true)).toBe("needsPrice");
    expect(modelState({ ...deployment, has_price: true }, true)).toBe("notInUse");
  });
  it("names each state in use", () => {
    expect(modelState({ status: "preview", has_price: true }, true)).toBe("preview");
    expect(modelState({ status: "enabled", has_price: true }, true)).toBe("on");
    expect(modelState({ status: "disabled", has_price: true }, true)).toBe("blocked");
    expect(modelState({ status: "retired", has_price: true }, true)).toBe("retired");
  });
  it("puts outside the region first, whatever else is true", () => {
    expect(modelState({ status: "enabled", has_price: true }, false)).toBe("notAllowed");
  });
});

describe("dollars", () => {
  it("keeps the exact amount, with at least two decimals and no float", () => {
    expect(dollars("2.00000000")).toBe("$2.00");
    expect(dollars("0.01000000")).toBe("$0.01");
    expect(dollars("0.00012500")).toBe("$0.000125");
    expect(dollars("12345678901.5")).toBe("$12345678901.50");
    expect(dollars("3")).toBe("$3.00");
  });
});

describe("priceText", () => {
  it("shows input and output, as the design does", () => {
    const lines = [
      { unit: "input_token", from_input_tokens: 0, usd_per_million: "2.00000000" },
      { unit: "cached_input_token", from_input_tokens: 0, usd_per_million: "0.50000000" },
      { unit: "output_token", from_input_tokens: 0, usd_per_million: "10.00000000" },
    ];
    expect(priceText(lines)).toEqual({ input: "$2.00", output: "$10.00" });
    expect(priceText(lines.slice(0, 1))).toEqual({ input: "$2.00", output: null });
  });
});

describe("inForce", () => {
  const at = "2027-01-01T12:00:00Z";
  const price = (status: string, from: string, until: string | null) => ({
    status,
    valid_during: { from, until },
  });
  it("finds the approved price whose time holds the moment", () => {
    const old = price("approved", "2026-01-01T00:00:00Z", "2027-01-01T00:00:00Z");
    const now = price("approved", "2027-01-01T00:00:00Z", null);
    expect(inForce([old, now], at)).toBe(now);
  });
  it("skips proposed prices and prices that have not started or have ended", () => {
    expect(inForce([price("proposed", "2026-01-01T00:00:00Z", null)], at)).toBeUndefined();
    expect(inForce([price("approved", "2027-02-01T00:00:00Z", null)], at)).toBeUndefined();
    expect(inForce([price("approved", "2026-01-01T00:00:00Z", at)], at)).toBeUndefined();
  });
});

describe("latestPerAbility", () => {
  it("keeps the newest test of each ability", () => {
    const tests = [
      { ability: "chat", result: "failed", tested_at: "2027-01-01T01:00:00Z" },
      { ability: "chat", result: "works", tested_at: "2027-01-01T02:00:00Z" },
      { ability: "tools", result: "not_possible", tested_at: "2027-01-01T01:00:00Z" },
    ];
    const latest = latestPerAbility(tests);
    expect(latest.get("chat")?.result).toBe("works");
    expect(latest.get("tools")?.result).toBe("not_possible");
  });
});

describe("priceLines", () => {
  it("keeps the amounts typed, as text, without a dollar sign, and skips empty ones", () => {
    expect(priceLines({ input: " $0.10 ", cached: "", output: "0.40" })).toEqual([
      { unit: "input_token", usd_per_million: "0.10" },
      { unit: "output_token", usd_per_million: "0.40" },
    ]);
    expect(priceLines({ input: "", cached: "", output: "" })).toEqual([]);
  });
});

describe("priceFor", () => {
  const at = "2027-01-10T00:00:00Z";
  const price = (
    id: string,
    model: string,
    organization_id: string | null,
    from = "2027-01-01T00:00:00Z",
  ) => ({
    id,
    model_id: model,
    organization_id,
    status: "approved",
    valid_during: { from, until: null },
  });
  it("takes the company's contract price before the public price, as the cost does", () => {
    const found = priceFor([price("public", "m", null), price("contract", "m", "org")], "m", at);
    expect(found?.id).toBe("contract");
  });
  it("falls back to the public price, and finds nothing for another model", () => {
    expect(priceFor([price("public", "m", null)], "m", at)?.id).toBe("public");
    expect(priceFor([price("public", "m", null)], "other", at)).toBeUndefined();
  });
  it("skips a contract price that has not started", () => {
    const later = price("contract", "m", "org", "2027-02-01T00:00:00Z");
    expect(priceFor([price("public", "m", null), later], "m", at)?.id).toBe("public");
  });
});
