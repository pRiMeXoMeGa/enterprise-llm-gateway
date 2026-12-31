import { describe, expect, it } from "vitest";
import { PROJECT_ROLES, rolesToGive } from "./roles";

describe("roles a person may give", () => {
  it("leaves out Finance admin for an organization admin, as decided", () => {
    expect(rolesToGive(false)).not.toContain("finance_admin");
    expect(rolesToGive(false)).toContain("organization_admin");
  });

  it("lets a platform owner give every role", () => {
    expect(rolesToGive(true)).toContain("finance_admin");
  });

  it("never offers the prompt reader as a role of its own", () => {
    expect(rolesToGive(true)).not.toContain("prompt_reader");
    expect(PROJECT_ROLES).toEqual(["project_admin", "developer"]);
  });
});
