/** How the pages say what a connected model's state is, and show its price. The server decides what is allowed:
 * these only choose the words. */

export type ModelState = "notAllowed" | "retired" | "blocked" | "on" | "preview" | "needsPrice" | "notInUse";

export function modelState(d: { status: string; has_price: boolean }, allowedHere: boolean): ModelState {
  if (!allowedHere) return "notAllowed";
  switch (d.status) {
    case "retired":
      return "retired";
    case "disabled":
      return "blocked";
    case "enabled":
      return "on";
    case "preview":
      return "preview";
    default:
      return d.has_price ? "notInUse" : "needsPrice";
  }
}

/** US dollars from the exact decimal text the server sends, never through a floating-point number. */
export function dollars(text: string): string {
  const [whole = "0", part = ""] = text.split(".");
  const trimmed = part.replace(/0+$/, "");
  return `$${whole}.${trimmed.padEnd(2, "0")}`;
}

type Line = { unit: string; from_input_tokens?: number; usd_per_million: string };

/** The price of one million tokens in and out, at the first step, as the design shows it. */
export function priceText(lines: Line[] = []): { input: string | null; output: string | null } {
  const at = (unit: string) => lines.find((l) => l.unit === unit && (l.from_input_tokens ?? 0) === 0);
  const input = at("input_token");
  const output = at("output_token");
  return {
    input: input ? dollars(input.usd_per_million) : null,
    output: output ? dollars(output.usd_per_million) : null,
  };
}

type Period = { from?: string; until?: string | null };

/** The approved price in force at a moment: its time began at or before it and ends after it. The times are
 * the server's, all in UTC, so they compare as text. */
export function inForce<T extends { status: string; valid_during: Period }>(
  prices: T[],
  at: string,
): T | undefined {
  return prices.find(
    (p) =>
      p.status === "approved" &&
      p.valid_during.from !== undefined &&
      Date.parse(p.valid_during.from) <= Date.parse(at) &&
      (!p.valid_during.until || Date.parse(p.valid_during.until) > Date.parse(at)),
  );
}

/** The newest test of each ability. */
export function latestPerAbility<T extends { ability: string; tested_at: string }>(
  tests: T[],
): Map<string, T> {
  const found = new Map<string, T>();
  for (const test of tests) {
    const seen = found.get(test.ability);
    if (!seen || seen.tested_at < test.tested_at) found.set(test.ability, test);
  }
  return found;
}

/** A price as typed in the form: dollars for one million tokens. */
/** The price in force for one model at a moment: the company's own contract price first, then the public price,
 * as the server's calculator chooses it. */
export function priceFor<
  T extends { status: string; model_id: string; organization_id?: string | null; valid_during: Period },
>(prices: T[], model: string, at: string): T | undefined {
  const mine = prices.filter((p) => p.model_id === model);
  return (
    inForce(
      mine.filter((p) => p.organization_id),
      at,
    ) ??
    inForce(
      mine.filter((p) => !p.organization_id),
      at,
    )
  );
}

export type TypedPrice = { input: string; cached: string; output: string };
export const NO_PRICE: TypedPrice = { input: "", cached: "", output: "" };
const UNITS = { input: "input_token", cached: "cached_input_token", output: "output_token" } as const;

/** The lines of a price as the API takes them: the exact text typed, never a floating-point number. The server
 * checks each amount; an empty field is left out. */
export function priceLines(price: TypedPrice) {
  return (Object.keys(UNITS) as (keyof TypedPrice)[])
    .map((k) => ({ unit: UNITS[k], usd_per_million: price[k].trim().replace(/^\$/, "") }))
    .filter((line) => line.usd_per_million !== "");
}
