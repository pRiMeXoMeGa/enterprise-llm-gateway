// The one part of Node the product journey uses, without Node's type package.
declare module "node:child_process" {
  export function execFileSync(
    file: string,
    args: string[],
    options: { env: Record<string, string | undefined>; encoding: "utf8"; cwd?: string },
  ): string;
}
