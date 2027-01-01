import { describe, expect, it } from "vitest";
import { stateOf } from "./keys";

const key = {
  organization_id: "o",
  id: "k",
  project_id: "p",
  name: "Made-up key",
  key_prefix: "gw_uae_abcd",
  last_four: "wxyz",
  allowed_ips: [],
  created_by: "u",
  created_at: "2027-01-01T00:00:00Z",
  expires_at: "2027-02-01T00:00:00Z",
};
const now = Date.parse("2027-01-15T00:00:00Z");

describe("what a key's state is shown as", () => {
  it("is in use until its end, and ended after it", () => {
    expect(stateOf(key, now)).toBe("active");
    expect(stateOf(key, Date.parse("2027-02-01T00:00:00Z"))).toBe("ended");
  });
  it("is replaced while the old key still works, and revoked above all", () => {
    expect(stateOf({ ...key, replaced_by: "n" }, now)).toBe("replaced");
    expect(stateOf({ ...key, replaced_by: "n", revoked_at: "2027-01-10T00:00:00Z" }, now)).toBe("revoked");
  });
});
