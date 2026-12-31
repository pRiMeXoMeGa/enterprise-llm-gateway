import type { z } from "zod";

/** Checks form values with a schema whose messages are text names from the language file, such as
 * "common.required". Returns the first problem of each field, or null when every value is good. */
export function problems<T extends Record<string, unknown>>(
  schema: z.ZodType<T>,
  values: T,
): Partial<Record<keyof T, string>> | null {
  const result = schema.safeParse(values);
  if (result.success) return null;
  const found: Partial<Record<keyof T, string>> = {};
  for (const issue of result.error.issues) {
    const field = issue.path[0] as keyof T;
    found[field] ??= issue.message;
  }
  return found;
}

export const CODE = /^(\d{6}|[A-Za-z0-9-]{8,24})$/;
