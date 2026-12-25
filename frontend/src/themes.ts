export const themes = [
  { id: "classic", name: "AHT Classic", description: "الأزرق والفيروزي", color: "#14b8a6" },
  { id: "emerald", name: "Emerald Business", description: "الأخضر والأبيض", color: "#16a34a" },
  { id: "purple", name: "Royal Purple", description: "البنفسجي الملكي", color: "#8b5cf6" },
  { id: "midnight", name: "Midnight Dark", description: "الوضع الليلي", color: "#38bdf8" },
  { id: "gold", name: "Black & Gold", description: "الأسود والذهبي", color: "#d4a84b" },
  { id: "sand", name: "Warm Sand", description: "البيج الدافئ", color: "#b7793d" },
] as const;
export type ThemeId = typeof themes[number]["id"];
const key = "aht-rms-ui-theme";
export function readTheme(): ThemeId {
  try { const value = localStorage.getItem(key); return themes.find(t => t.id === value)?.id || "classic"; }
  catch { return "classic"; }
}
export function applyTheme(id: ThemeId) {
  document.documentElement.dataset.theme = id;
  try { localStorage.setItem(key, id); } catch { /* theme still applies for this session */ }
}
