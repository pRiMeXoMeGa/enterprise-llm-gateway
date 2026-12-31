// The roles a person can hold, as the API names them. Their names and explanations are in the language file,
// under roles.<code>. docs/identity-and-access.md says what each may do.

export const ROLES = [
  "organization_admin",
  "security_admin",
  "finance_admin",
  "project_admin",
  "developer",
  "analyst",
  "auditor",
] as const;
export type Role = (typeof ROLES)[number];

/** These two count in one project only, so they need one. */
export const PROJECT_ROLES: readonly Role[] = ["project_admin", "developer"];

/** Nobody gives a role with more rights than their own (docs/decisions.md): Finance admin may change prices,
 * which an organization admin may not, so only a platform owner gives it. The server refuses the rest too. */
export function rolesToGive(platformOwner: boolean): Role[] {
  return ROLES.filter((r) => platformOwner || r !== "finance_admin");
}

export const isRole = (code: string): code is Role => (ROLES as readonly string[]).includes(code);
