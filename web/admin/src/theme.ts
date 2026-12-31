export type Theme = "system" | "light" | "dark";
const KEY = "llm-gateway-theme";

export function savedTheme(): Theme {
  const found = typeof localStorage === "undefined" ? null : localStorage.getItem(KEY);
  return found === "light" || found === "dark" ? found : "system";
}

/** Light or dark: the same pages with other color values. "system" follows the device. */
export function applyTheme(theme: Theme = savedTheme()): void {
  if (theme === "system") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, theme);
  const dark =
    theme === "dark" || (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
}
