export function normalizeSearch(value: string): string {
  return value.toLocaleLowerCase().normalize("NFKC").replace(/[\u064B-\u065F\u0670]/g, "").replace(/[أإآ]/g, "ا").replace(/ى/g, "ي").trim();
}

export function matchesSearch(value: unknown, query: string): boolean {
  const terms = normalizeSearch(query).split(/\s+/).filter(Boolean);
  if (!terms.length) return true;
  const flatten = (input: unknown): string => {
    if (input == null) return "";
    if (typeof input === "object") return Object.values(input).map(flatten).join(" ");
    return String(input);
  };
  const text = normalizeSearch(flatten(value));
  return terms.every(term => text.includes(term));
}
