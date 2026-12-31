import { QueryClient, queryOptions, useQuery } from "@tanstack/react-query";
import { allowedMenu } from "@/menu";
import { ApiFailure, api, call, type Schemas } from "./client";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: (count, error) =>
        count < 2 && !(error instanceof ApiFailure && error.status >= 400 && error.status < 500),
    },
  },
});

export type Me = Awaited<ReturnType<typeof readMe>>;
export type Organization = NonNullable<Me>["organizations"][number];
export type Session = Schemas["Session"];
export type SecondFactor = Schemas["SecondFactor"];

/** The signed-in person, or null for someone signed out. */
async function readMe() {
  try {
    return await call(api.GET("/me"));
  } catch (e) {
    if (e instanceof ApiFailure && e.status === 401) return null;
    throw e;
  }
}

export const meQuery = queryOptions({ queryKey: ["me"], queryFn: readMe });
export const methodsQuery = queryOptions({
  queryKey: ["sign-in-methods"],
  queryFn: () => call(api.GET("/auth/methods")),
  staleTime: Number.POSITIVE_INFINITY,
});

export function useMe() {
  return useQuery(meQuery);
}

export function useMethods() {
  return useQuery(methodsQuery);
}

/** The region of this copy, such as "uae", once it is known. */
export function useRegion(): string | undefined {
  return useMethods().data?.region;
}

export function useStandIns(enabled: boolean) {
  return useQuery({
    queryKey: ["stand-ins"],
    queryFn: () => call(api.GET("/stand-ins")),
    enabled,
    staleTime: 5 * 60_000,
  });
}

export function useMySessions() {
  return useQuery({ queryKey: ["me", "sessions"], queryFn: () => call(api.GET("/me/sessions")) });
}

export function useMySecondFactors() {
  return useQuery({ queryKey: ["me", "second-factors"], queryFn: () => call(api.GET("/me/second-factors")) });
}

/** The menu this person may use in an organization. */
export function menuIn(org: Organization | undefined) {
  return allowedMenu(new Set(org?.permissions ?? []), permissionsIn(org));
}

/** Every permission a person has in an organization, also those given for one of its projects. */
export function permissionsIn(org: Organization | undefined): Set<string> {
  if (!org) return new Set();
  const fromProjects = Object.values(org.project_permissions as Record<string, string[]>).flat();
  return new Set([...org.permissions, ...fromProjects]);
}

export type Member = Schemas["Member"];
export type Project = Schemas["Project"];
export type Team = Schemas["Team"];
export type AuditEvent = Schemas["AuditEvent"];
export type OrganizationRecord = Schemas["Organization"];
type Page<T> = { items: T[]; next_cursor: string | null };

/** Every row of a list, page after page. Lists here stay short: projects, teams and names. */
export async function everyPage<T>(read: (cursor: string | undefined) => Promise<Page<T>>): Promise<T[]> {
  const rows: T[] = [];
  let cursor: string | undefined;
  do {
    const page = await read(cursor);
    rows.push(...page.items);
    cursor = page.next_cursor ?? undefined;
  } while (cursor);
  return rows;
}

const inOrg = (org: string) => ({ organization_id: org });

/** Whether a person may read the list of names: with a role that reads members or manages projects. */
export function mayReadNames(org: Organization): boolean {
  const held = permissionsIn(org);
  return held.has("members.read") || held.has("projects.manage");
}

/** Names and addresses of the active people, for choosing someone. Project admins may read it too; for others it
 * is never asked for, as the server refuses it and logs the try. */
export function useMemberNames(organization: Organization) {
  const org = organization.id;
  return useQuery({
    queryKey: ["org", org, "member-names"],
    enabled: mayReadNames(organization),
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/member-names", {
            params: { path: inOrg(org), query: { limit: 200, ...(cursor ? { cursor } : {}) } },
          }),
        ),
      ),
  });
}

export function useProjects(org: string) {
  return useQuery({
    queryKey: ["org", org, "projects"],
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/projects", {
            params: { path: inOrg(org), query: { limit: 200, ...(cursor ? { cursor } : {}) } },
          }),
        ),
      ),
  });
}

export function useTeams(org: string) {
  return useQuery({
    queryKey: ["org", org, "teams"],
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/teams", {
            params: { path: inOrg(org), query: { limit: 200, ...(cursor ? { cursor } : {}) } },
          }),
        ),
      ),
  });
}

/** Everyone in a team, read from the server now. */
export function teamMembersOf(org: string, team: string) {
  return everyPage((cursor) =>
    call(
      api.GET("/organizations/{organization_id}/teams/{team_id}/members", {
        params: {
          path: { ...inOrg(org), team_id: team },
          query: { limit: 200, ...(cursor ? { cursor } : {}) },
        },
      }),
    ),
  );
}

export function useTeamMembers(org: string, team: string) {
  return useQuery({
    queryKey: ["org", org, "teams", team, "members"],
    queryFn: () => teamMembersOf(org, team),
  });
}

/** Forgets what was read of an organization, after a change. */
export function refreshOrg(org: string, ...part: string[]) {
  return queryClient.invalidateQueries({ queryKey: ["org", org, ...part] });
}
