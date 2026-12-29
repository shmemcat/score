import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  accountLogin,
  accountLogout,
  addRound,
  closeLobby,
  deleteLastRound,
  finishLobby,
  removeColumn,
  setCsrfToken,
  setRoundScore,
} from "./api";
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

describe("getGuestToken length cap and memory fallback", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("regenerates stored guest tokens longer than 90 characters", () => {
    localStorage.setItem("score_guest_token", "a".repeat(95));
    const token = getGuestToken();
    expect(token.length).toBeLessThanOrEqual(90);
    expect(token.length).toBeGreaterThanOrEqual(16);
  });

  it("caches a stable in-memory guest token when localStorage.getItem throws", async () => {
    vi.resetModules();
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("Access denied", "SecurityError");
    });

    const { getGuestToken: freshGetGuestToken } = await import("./guest");
    const first = freshGetGuestToken();
    const second = freshGetGuestToken();
    const third = freshGetGuestToken();

    expect(first).toMatch(/^[A-Za-z0-9_-]{16,90}$/);
    expect(second).toBe(first);
    expect(third).toBe(first);
  });

  it("caches a stable in-memory guest token when localStorage.setItem throws", async () => {
    vi.resetModules();
    vi.spyOn(Storage.prototype, "getItem").mockReturnValue(null);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("Quota exceeded", "QuotaExceededError");
    });

    const { getGuestToken: freshGetGuestToken } = await import("./guest");
    const first = freshGetGuestToken();
    const second = freshGetGuestToken();

    expect(first).toMatch(/^[A-Za-z0-9_-]{16,90}$/);
    expect(second).toBe(first);
  });
});

describe("expectedRevision on structural mutations", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("includes expectedRevision for structural mutations and omits it for setRoundScore", async () => {
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(jsonResponse({ lobby: { id: "l1", code: "1234", revision: 8 } }, 200)),
    );
    vi.stubGlobal("fetch", fetchMock);

    await addRound("1234", 7);
    await deleteLastRound("1234", 7);
    await finishLobby("1234", 7);
    await closeLobby("1234", 7);
    await removeColumn("1234", "col-2", 7);
    await setRoundScore("1234", { round: 1, columnId: "col-1", value: 12 });

    expect(fetchMock).toHaveBeenCalledTimes(6);
    for (let i = 0; i < 5; i += 1) {
      const parsed = JSON.parse((fetchMock.mock.calls[i][1] as RequestInit).body as string);
      expect(parsed.expectedRevision).toBe(7);
      expect(typeof parsed.actionId).toBe("string");
    }
    const scoreBody = JSON.parse((fetchMock.mock.calls[5][1] as RequestInit).body as string);
    expect(scoreBody).not.toHaveProperty("expectedRevision");
    expect(scoreBody.value).toBe(12);
  });
});
