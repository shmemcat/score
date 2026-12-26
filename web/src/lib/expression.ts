/**
 * Safe integer math expression evaluator (supports +, -, and leading sign).
 * Examples: "15+10+5" -> 30, "-2+10" -> 8, "50-15" -> 35.
 */
export function evaluateScoreExpression(raw: string): number | null {
  const cleaned = raw.replace(/\s+/g, "");
  if (!cleaned) return null;
  if (!/^[+-]?\d+(?:[+-]\d+)*$/.test(cleaned)) {
    return null;
  }
  const tokens = cleaned.match(/[+-]?\d+/g);
  if (!tokens) return null;
  let total = 0;
  for (const token of tokens) {
    const num = Number.parseInt(token, 10);
    if (!Number.isFinite(num)) return null;
    total += num;
  }
  if (!Number.isSafeInteger(total) || total < -1_000_000 || total > 1_000_000) {
    return null;
  }
  return total;
}
