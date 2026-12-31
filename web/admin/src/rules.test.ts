// The rules every page follows (CLAUDE.md, docs/architecture/languages.md). A page that breaks one stops the checks.
import { parseAst } from "vite";
import { describe, expect, it } from "vitest";
import en from "./locales/en.json";

// Every page file and every language file, read as text when the tests start.
const CODE = import.meta.glob(["./**/*.{ts,tsx,css}", "!./**/*.test.*", "!./api/**"], {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;
const LANGUAGE_FILES = import.meta.glob("./locales/*.json", { import: "default", eager: true }) as Record<
  string,
  object
>;
const files = (ending: RegExp) => Object.entries(CODE).filter(([path]) => ending.test(path));

// Attributes that people read or hear: their words must come from the language file too.
const SPOKEN = new Set([
  "aria-label",
  "aria-description",
  "aria-placeholder",
  "aria-roledescription",
  "aria-valuetext",
  "title",
  "placeholder",
  "alt",
  "label",
  "description",
  "caption",
  "hint",
  "error",
]);
const WORDS = /\p{L}/u;

type Node = { type: string; [key: string]: unknown };

/** The texts a value can show: plain strings, and strings chosen with ?:, && or ||, or joined with +.
 * A call such as t("common.save") is not followed: its strings are names, not texts. */
function textsIn(node: Node | null | undefined): string[] {
  if (!node) return [];
  switch (node.type) {
    case "Literal":
      return typeof node.value === "string" ? [node.value] : [];
    case "TemplateLiteral":
      return [(node.quasis as { value: { raw: string } }[]).map((q) => q.value.raw).join("")];
    case "ConditionalExpression":
      return [...textsIn(node.consequent as Node), ...textsIn(node.alternate as Node)];
    case "LogicalExpression":
    case "BinaryExpression":
      return [...textsIn(node.left as Node), ...textsIn(node.right as Node)];
    case "ParenthesizedExpression":
    case "TSAsExpression":
    case "TSSatisfiesExpression":
    case "JSXExpressionContainer":
      return textsIn(node.expression as Node);
    default:
      return [];
  }
}

/** Every text written straight into page code: between tags, in a spoken attribute, or as {"..."} in a tag. */
function fixedTexts(code: string, lang: "tsx" | "ts" = "tsx"): string[] {
  const found: string[] = [];
  const keep = (texts: string[]) => found.push(...texts.filter((text) => WORDS.test(text)));
  const visit = (node: unknown, insideJsx: boolean): void => {
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) {
      for (const n of node) visit(n, insideJsx);
      return;
    }
    const n = node as Node;
    if (n.type === "JSXText" && WORDS.test(String(n.value))) found.push(String(n.value).trim());
    if (n.type === "JSXAttribute" && SPOKEN.has(String((n.name as Node).name)))
      keep(textsIn(n.value as Node | null));
    if (insideJsx && n.type === "JSXExpressionContainer") keep(textsIn(n));
    const jsx = n.type === "JSXElement" || n.type === "JSXFragment";
    for (const [key, value] of Object.entries(n)) {
      if (key !== "type") visit(value, key === "children" ? jsx : insideJsx && key !== "openingElement");
    }
  };
  visit(parseAst(code, { lang }), false);
  return found;
}

// "start" and "end" turn around for right-to-left languages; "left" and "right" do not.
const SIDES = [
  /(?<![\w-])-?(?:m|p|border|rounded|scroll-m|scroll-p)[lr]-/,
  /(?<![\w-])(?:rounded|border)-[lr](?![\w])/,
  /(?<![\w-])rounded-[tb][lr](?![\w])/,
  /(?<![\w-])-?(?:left|right)-(?:\d|\[|auto|full|px)/,
  /(?<![\w-])(?:text|float|clear)-(?:left|right)(?![\w-])/,
  /(?:margin|padding|border|inset)-(?:left|right)/,
  /(?:^|[\s;{])(?:left|right)\s*:/m,
];

function sideWords(code: string): string[] {
  const withoutComments = code.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
  return SIDES.flatMap((rule) => withoutComments.match(rule) ?? []);
}

function keys(texts: object, prefix = ""): string[] {
  return Object.entries(texts).flatMap(([k, v]) =>
    typeof v === "object" ? keys(v as object, `${prefix}${k}.`) : [`${prefix}${k}`],
  );
}

describe("no fixed text in page code", () => {
  it("finds text written between tags, in spoken attributes and as a literal", () => {
    expect(fixedTexts(`<p>Save</p>`)).toEqual(["Save"]);
    expect(fixedTexts(`<button aria-label="Close" />`)).toEqual(["Close"]);
    expect(fixedTexts(`<p>{"Hello"}</p>`)).toHaveLength(1);
    expect(fixedTexts(`<p className="grid gap-2">{t("common.save")}</p>`)).toEqual([]);
    expect(fixedTexts(`<p>{\`Hi \${name}\`}</p>`)).toEqual(["Hi "]);
    expect(fixedTexts(`<p>{" "}</p>`)).toEqual([]);
    expect(fixedTexts(`<p>{ok ? "Saved" : "Failed"}</p>`)).toEqual(["Saved", "Failed"]);
    expect(fixedTexts(`<p>{busy && "Working"}</p>`)).toEqual(["Working"]);
    expect(fixedTexts(`<p>{"Hello " + name}</p>`)).toEqual(["Hello "]);
    expect(fixedTexts(`<button aria-label={"Close"} />`)).toEqual(["Close"]);
    expect(fixedTexts(`<button aria-label={open ? "Close" : t("common.open")} />`)).toEqual(["Close"]);
    expect(fixedTexts(`<Dialog description="Delete this forever" />`)).toEqual(["Delete this forever"]);
    expect(fixedTexts(`<DataTable caption="Devices" />`)).toEqual(["Devices"]);
    expect(fixedTexts(`<Field label="Name" hint="Your full name" error="Wrong" />`)).toHaveLength(3);
    // Names of texts, class names and other values that nobody reads are fine.
    expect(
      fixedTexts(`<p className={cn("grid", ok && "hidden")}>{t(ok ? "common.save" : "common.cancel")}</p>`),
    ).toEqual([]);
    expect(fixedTexts(`<Button variant={ok ? "main" : "quiet"} type="submit" />`)).toEqual([]);
    expect(fixedTexts(`const k = "common.save"; <p>{t(k)}</p>`)).toEqual([]);
  });

  it("reads the page files", () => expect(files(/\.tsx$/).length).toBeGreaterThan(20));

  it.each(files(/\.tsx$/))("%s has no text of its own", (_, code) => {
    expect(fixedTexts(code)).toEqual([]);
  });
});

describe("start and end, never left and right", () => {
  it("finds left and right in class names and styles", () => {
    expect(sideWords(`className="ml-2"`)).toHaveLength(1);
    expect(sideWords(`className="text-left"`)).toHaveLength(1);
    expect(sideWords(`a { margin-left: 1px }`)).toHaveLength(1);
    expect(sideWords(`className="-ml-2"`)).toHaveLength(1);
    expect(sideWords(`className="-left-2"`)).toHaveLength(1);
    expect(sideWords(`className="rounded-tl-lg"`)).toHaveLength(1);
    expect(sideWords(`className="rounded-br"`)).toHaveLength(1);
    expect(
      sideWords(`className="ms-2 ps-4 -ms-2 text-start border-s-4 start-2 -start-2 rounded-ss-lg rounded-e"`),
    ).toEqual([]);
  });

  it.each(files(/\.(tsx?|css)$/))("%s says start and end", (_, code) => {
    expect(sideWords(code)).toEqual([]);
  });
});

describe("the language files", () => {
  it("all have the same texts as English", () => {
    expect(Object.keys(LANGUAGE_FILES)).toContain("./locales/en.json");
    for (const [file, other] of Object.entries(LANGUAGE_FILES))
      expect(keys(other).sort(), file).toEqual(keys(en).sort());
  });

  it("never leave a text empty", () => {
    const empty = keys(en).filter(
      (k) => k.split(".").reduce<unknown>((o, p) => (o as Record<string, unknown>)[p], en) === "",
    );
    expect(empty).toEqual([]);
  });
});
