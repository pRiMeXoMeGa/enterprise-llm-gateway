// Money stays exact: amounts arrive as decimal text and are counted as whole numbers, never as floating point.

const DECIMAL = /^(\d+)(?:\.(\d+))?$/;
const SCALE = 6; // places kept when turning text into a whole number: more than any price here uses

/** The amount as a whole number of millionths. */
function units(text: string): bigint {
  const found = DECIMAL.exec(text.trim());
  if (!found) throw new Error("Not a decimal amount.");
  const [, whole = "0", part = ""] = found;
  return BigInt(whole + part.slice(0, SCALE).padEnd(SCALE, "0"));
}

/** Budget used, as docs/dashboard-formulas.md defines it: money spent ÷ budget. In percent, with one place,
 * rounded half up, such as "56.2". Null when there is no budget. */
export function budgetUsed(spent: string, budget: string | null): string | null {
  if (budget === null || units(budget) === 0n) return null;
  const tenths = (units(spent) * 2000n + units(budget)) / (units(budget) * 2n); // round half up
  return `${tenths / 10n}.${tenths % 10n}`;
}

/** An amount a person may type: a decimal with at most two places. */
export function isMoney(text: string): boolean {
  return /^\d{1,12}(\.\d{1,2})?$/.test(text.trim());
}

/** An amount for reading, such as "$1,000.00", formatted from its text so nothing is lost. */
export function showMoney(text: string, language: string, currency = "USD"): string {
  const format = new Intl.NumberFormat(language, { style: "currency", currency });
  return format.format(text as unknown as number); // Intl reads decimal text exactly
}
