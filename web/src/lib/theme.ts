export type ThemeMode = "dark" | "light";

const STORAGE_KEY = "cards-theme";

export function readTheme(): ThemeMode {
  try {
    const saved = localStorage.getItem(STORAGE_KEY) || localStorage.getItem("theme");
    if (saved === "light" || saved === "dark") {
      return saved;
    }
  } catch {
    // Ignore storage errors
  }
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

export function applyTheme(mode: ThemeMode): void {
  document.documentElement.dataset.theme = mode;
  document
    .querySelector('meta[name="theme-color"]')
    ?.setAttribute("content", mode === "light" ? "#f7f3ee" : "#191b22");
  try {
    localStorage.setItem(STORAGE_KEY, mode);
    localStorage.setItem("theme", mode);
  } catch {
    // Ignore storage errors
  }
}
