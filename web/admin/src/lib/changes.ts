// When two people change the same record, the second one's change is refused (412 changed_by_someone_else).
// These say what the first person changed, and what a change sends, so the second can decide and try again.

export type Difference<K> = { field: K; before: unknown; after: unknown };

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** The fields of `shown` whose value differs between the version read and the newest one. */
export function changedMeanwhile<T extends object, K extends keyof T>(
  read: T,
  newest: T,
  shown: K[],
): Difference<K>[] {
  return shown
    .filter((field) => !same(read[field], newest[field]))
    .map((field) => ({ field, before: read[field], after: newest[field] }));
}

/** Only the fields the person changed, so a change never sends back values that someone else changed. */
export function onlyChanged<T extends object>(read: T, edited: T): Partial<T> {
  const changed: Partial<T> = {};
  for (const field of Object.keys(edited) as (keyof T)[]) {
    if (!same(read[field], edited[field])) changed[field] = edited[field];
  }
  return changed;
}
