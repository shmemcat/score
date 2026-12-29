import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(resolve(__dirname, "styles.css"), "utf-8");

describe("responsive mobile layout rules in styles.css", () => {
  it("guards all auto-fill responsive grids with min(..., 100%) to avoid 320px overflow", () => {
    const rawMinmaxPx = css.match(/minmax\(\s*\d+px\s*,\s*1fr\s*\)/g);
    expect(rawMinmaxPx).toBeNull();
    expect(css).toContain("minmax(min(220px, 100%), 1fr)");
    expect(css).toContain("minmax(min(230px, 100%), 1fr)");
    expect(css).toContain("minmax(min(240px, 100%), 1fr)");
    expect(css).toContain("minmax(min(180px, 100%), 1fr)");
  });

  it("narrows .site-shell gutters and wraps .inline-add-row inside @media (max-width: 640px)", () => {
    const mediaStart = css.indexOf("@media (max-width: 640px)");
    expect(mediaStart).toBeGreaterThan(-1);
    const mobileBlock = css.slice(mediaStart);
    expect(mobileBlock).toMatch(/\.site-shell\s*\{[^}]*width:\s*calc\(100%\s*-\s*28px\)/);
    expect(mobileBlock).toMatch(/\.inline-add-row\s*\{[^}]*flex-wrap:\s*wrap/);
  });

  it("allows .nav-account to truncate safely with min-width: 0", () => {
    expect(css).toMatch(/\.nav-account\s*\{[^}]*min-width:\s*0/);
    expect(css).toMatch(/\.nav-account\s*>\s*span:last-child\s*\{[^}]*text-overflow:\s*ellipsis/);
  });

  it("wraps modal action rows and constrains manage column names to avoid 320px-360px overflow", () => {
    expect(css).toMatch(/\.modal-actions\s*\{[^}]*flex-wrap:\s*wrap/);
    expect(css).toMatch(/\.manage-col-row\s*\{[^}]*flex-wrap:\s*wrap/);
    expect(css).toMatch(/\.manage-col-btns\s*\{[^}]*flex-wrap:\s*wrap/);
    expect(css).toMatch(/\.manage-danger-zone\s*\{[^}]*flex-wrap:\s*wrap/);
    expect(css).toMatch(/\.manage-col-row\s*>\s*div:first-child\s*\{[^}]*min-width:\s*0/);
    expect(css).toMatch(
      /\.manage-col-row\s*>\s*div:first-child\s+strong\s*\{[^}]*min-width:\s*0[^}]*text-overflow:\s*ellipsis/,
    );
  });
});
