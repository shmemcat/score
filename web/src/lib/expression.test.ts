import { describe, expect, it } from "vitest";
import { evaluateScoreExpression } from "./expression";

describe("evaluateScoreExpression", () => {
  it("evaluates simple integers and negative numbers", () => {
    expect(evaluateScoreExpression("42")).toBe(42);
    expect(evaluateScoreExpression("-12")).toBe(-12);
    expect(evaluateScoreExpression("0")).toBe(0);
  });

  it("evaluates multi-term addition and subtraction", () => {
    expect(evaluateScoreExpression("15+10+5")).toBe(30);
    expect(evaluateScoreExpression("500+300-100")).toBe(700);
    expect(evaluateScoreExpression("-2+10")).toBe(8);
  });

  it("rejects empty or invalid expressions", () => {
    expect(evaluateScoreExpression("")).toBeNull();
    expect(evaluateScoreExpression("12+")).toBeNull();
    expect(evaluateScoreExpression("abc")).toBeNull();
  });
});
