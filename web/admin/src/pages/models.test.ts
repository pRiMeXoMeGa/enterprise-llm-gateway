import { describe, expect, it } from "vitest";
import type { Account } from "./models";
import { isDue, stateOf } from "./models";

const account = (
  changes: Partial<Account> = {},
  secret: Partial<NonNullable<Account["current_secret"]>> = {},
) =>
  ({
    status: "active",
    allowed_here: true,
    current_secret: {
      id: "c",
      last_four: "4f2a",
      created_at: "2026-10-01T00:00:00Z",
      rotate_by: "2026-12-30",
      last_test_ok: true,
      ...secret,
    },
    ...changes,
  }) as Account;

describe("the state of a provider account", () => {
  it("says first when the region does not allow its address", () => {
    expect(stateOf(account({ allowed_here: false, status: "disabled" }))).toBe("notAllowed");
  });
  it("tells a failed test apart from an account switched off", () => {
    expect(stateOf(account({ status: "disabled" }, { last_test_ok: false }))).toBe("failed");
    expect(stateOf(account({ status: "disabled" }))).toBe("off");
  });
  it("asks for a change from the reminder day on", () => {
    expect(isDue(account(), "2026-12-29")).toBe(false);
    expect(isDue(account(), "2026-12-30")).toBe(true);
    expect(isDue(account({ current_secret: null }), "2030-01-01")).toBe(false);
  });
});
