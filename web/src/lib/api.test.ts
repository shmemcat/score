import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { accountLogin, accountLogout, setCsrfToken } from "./api";
import { getGuestToken } from "./guest";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("accountLogin and accountLogout CSRF recovery", () => {
  beforeEach(() => {
    setCsrfToken(null);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    setCsrfToken(null);
  });

  it("refreshes stale cachedCsrf and retries accountLogin once on 403 CSRF_INVALID", async () => {
    setCsrfToken("stale-token");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({ error: "Please refresh your account and try again.", code: "CSRF_INVALID" }, 403),
      )
      .mockResolvedValueOnce(jsonResponse({ user: null, csrf_token: "fresh-token" }, 200))
      .mockResolvedValueOnce(
        jsonResponse(
          {
            user: { id: "1", username: "Alice", profile_icon: "cat" },
            csrf_token: "post-login-token",
          },
          200,
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    const res = await accountLogin("alice", "secret");
    expect(res.user?.username).toBe("Alice");
    expect(res.csrf_token).toBe("post-login-token");
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect((fetchMock.mock.calls[0][1] as RequestInit).headers).toMatchObject({
      "X-CSRF-Token": "stale-token",
    });
    expect(fetchMock.mock.calls[1][0]).toBe("/api/account/session");
    expect((fetchMock.mock.calls[2][1] as RequestInit).headers).toMatchObject({
      "X-CSRF-Token": "fresh-token",
    });
  });

  it("refreshes stale cachedCsrf and retries accountLogout once on 403 CSRF_INVALID", async () => {
    setCsrfToken("stale-logout-token");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse({ error: "Expired token", code: "CSRF_INVALID" }, 403),
      )
      .mockResolvedValueOnce(
        jsonResponse({ user: { id: "1", username: "Alice", profile_icon: "cat" }, csrf_token: "fresh-logout-token" }, 200),
      )
      .mockResolvedValueOnce(jsonResponse({ ok: true, csrf_token: "anon-token" }, 200));
    vi.stubGlobal("fetch", fetchMock);

    await accountLogout();
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls[1][0]).toBe("/api/account/session");
    expect((fetchMock.mock.calls[2][1] as RequestInit).headers).toMatchObject({
      "X-CSRF-Token": "fresh-logout-token",
    });
  });
});

describe("getGuestToken length cap", () => {
  afterEach(() => {
    localStorage.clear();
  });

  it("regenerates stored guest tokens longer than 90 characters", () => {
    localStorage.setItem("score_guest_token", "a".repeat(95));
    const token = getGuestToken();
    expect(token.length).toBeLessThanOrEqual(90);
    expect(token.length).toBeGreaterThanOrEqual(16);
  });
});
