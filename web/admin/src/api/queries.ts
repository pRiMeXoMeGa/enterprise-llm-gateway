import { QueryClient, queryOptions, useQuery } from "@tanstack/react-query";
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

/** Every permission a person has in an organization, also those given for one of its projects. */
export function permissionsIn(org: Organization | undefined): Set<string> {
  if (!org) return new Set();
  const fromProjects = Object.values(org.project_permissions as Record<string, string[]>).flat();
  return new Set([...org.permissions, ...fromProjects]);
}
