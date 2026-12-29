import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const nginxConf = readFileSync(resolve(__dirname, "../nginx.conf"), "utf-8");

function getLocationBlock(signature: string): string {
  const escaped = signature.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = nginxConf.match(new RegExp(`location\\s+${escaped}\\s*\\{([\\s\\S]*?)\\n\\s*\\}`));
  expect(match, `Expected nginx location block for ${signature}`).not.toBeNull();
  return match![1];
}

describe("web/nginx.conf proxy and security header directives", () => {
  it("preserves upstream X-Forwarded-Proto via map instead of overwriting with $scheme", () => {
    expect(nginxConf).toMatch(
      /map\s+\$http_x_forwarded_proto\s+\$score_forwarded_proto\s*\{[\s\S]*?(?:''|"")\s+\$scheme;[\s\S]*?default\s+\$http_x_forwarded_proto;[\s\S]*?\}/,
    );
    expect(nginxConf).not.toMatch(/proxy_set_header\s+X-Forwarded-Proto\s+\$scheme;/);
  });

  it("hides and re-adds security and cache headers on all 4 proxy locations", () => {
    const proxyLocations = [
      "^~ /api/account/",
      "^~ /api/score/",
      "= /score/socket.io",
      "^~ /score/socket.io/",
    ];

    for (const loc of proxyLocations) {
      const block = getLocationBlock(loc);
      expect(block).toMatch(/proxy_set_header\s+X-Forwarded-Proto\s+\$score_forwarded_proto;/);
      expect(block).toMatch(/proxy_hide_header\s+Cache-Control;/);
      expect(block).toMatch(/proxy_hide_header\s+X-Content-Type-Options;/);
      expect(block).toMatch(/proxy_hide_header\s+Referrer-Policy;/);
      expect(block).toMatch(/add_header\s+Cache-Control\s+"no-store"\s+always;/);
      expect(block).toMatch(/add_header\s+X-Content-Type-Options\s+"?nosniff"?\s+always;/);
      expect(block).toMatch(
        /add_header\s+Referrer-Policy\s+"?strict-origin-when-cross-origin"?\s+always;/,
      );
    }
  });

  it("uses ^~ /assets/ and declares Cache-Control, X-Content-Type-Options, and Referrer-Policy", () => {
    const assetsBlock = getLocationBlock("^~ /assets/");
    expect(assetsBlock).toMatch(
      /add_header\s+Cache-Control\s+"public, max-age=31536000, immutable"\s+always;/,
    );
    expect(assetsBlock).toMatch(/add_header\s+X-Content-Type-Options\s+"?nosniff"?\s+always;/);
    expect(assetsBlock).toMatch(
      /add_header\s+Referrer-Policy\s+"?strict-origin-when-cross-origin"?\s+always;/,
    );
  });
});
