import type {
  AccountSessionResponse,
  LobbyView,
  OpenLobbySummary,
  PresetInfo,
  UserStatsResponse,
} from "../types";
import { getGuestToken } from "./guest";

let cachedCsrf: string | null = null;

export class ApiError extends Error {
  status: number;
  code?: string;
  lobby?: LobbyView;

  constructor(message: string, status: number, code?: string, lobby?: LobbyView) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.lobby = lobby;
  }
}

export function setCsrfToken(token: string | null): void {
  cachedCsrf = token;
}

export function newActionId(): string {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `act-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function cardsUserPageUrl(): string {
  if (typeof window === "undefined") return "https://cards.shmem.dev/user/";
  const host = window.location.hostname;
  if (host === "localhost" || host === "127.0.0.1") {
    return "http://localhost:3000/user/";
  }
  return "https://cards.shmem.dev/user/";
}

async function parseJson(response: Response): Promise<Record<string, unknown>> {
  try {
    return (await response.json()) as Record<string, unknown>;
  } catch {
    return {};
  }
}

export async function fetchAccountSession(): Promise<AccountSessionResponse | null> {
  try {
    const response = await fetch("/api/account/session", {
      credentials: "same-origin",
      cache: "no-store",
    });
    if (!response.ok) return null;
    const data = await parseJson(response);
    if (typeof data.csrf_token !== "string") return null;
    cachedCsrf = data.csrf_token;
    return {
      user: (data.user as AccountSessionResponse["user"]) || null,
      csrf_token: data.csrf_token,
    };
  } catch {
    return null;
  }
}

async function ensureCsrf(): Promise<string | null> {
  if (cachedCsrf) return cachedCsrf;
  const session = await fetchAccountSession();
  return session?.csrf_token ?? null;
}

async function accountPost(
  path: string,
  body: Record<string, unknown>,
  fallbackError: string,
): Promise<Record<string, unknown>> {
  const csrf = await ensureCsrf();
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (csrf) headers["X-CSRF-Token"] = csrf;
  const payload = JSON.stringify(body);

  let response = await fetch(`/api/account${path}`, {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    headers,
    body: payload,
  });
  let data = await parseJson(response);

  // Transparently refresh CSRF once if expired or rotated
  if (response.status === 403 && data.code === "CSRF_INVALID") {
    cachedCsrf = null;
    const freshCsrf = await ensureCsrf();
    if (freshCsrf) {
      response = await fetch(`/api/account${path}`, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { ...headers, "X-CSRF-Token": freshCsrf },
        body: payload,
      });
      data = await parseJson(response);
    }
  }

  if (!response.ok) {
    if (response.status === 403 && data.code === "CSRF_INVALID") {
      cachedCsrf = null;
    }
    throw new ApiError(
      String(data.error || fallbackError),
      response.status,
      typeof data.code === "string" ? data.code : undefined,
    );
  }

  cachedCsrf = typeof data.csrf_token === "string" ? data.csrf_token : null;
  return data;
}

export async function accountLogin(identifier: string, password: string): Promise<AccountSessionResponse> {
  const data = await accountPost(
    "/login",
    { username: identifier, password },
    "Sign in failed. Please check your credentials.",
  );
  return {
    user: (data.user as AccountSessionResponse["user"]) || null,
    csrf_token: String(data.csrf_token || ""),
  };
}

export async function accountLogout(): Promise<void> {
  await accountPost("/logout", {}, "Unable to sign out.");
}

async function scoreRequest<T>(
  path: string,
  options: { method?: "GET" | "POST"; body?: Record<string, unknown> } = {},
): Promise<T> {
  const method = options.method || "GET";
  const headers: Record<string, string> = {
    "X-Score-Guest-Token": getGuestToken(),
  };
  let payload: string | undefined;
  if (method === "POST") {
    headers["Content-Type"] = "application/json";
    if (cachedCsrf) {
      headers["X-CSRF-Token"] = cachedCsrf;
    }
    const bodyWithAction = {
      ...(options.body || {}),
      actionId: options.body?.actionId || newActionId(),
    };
    payload = JSON.stringify(bodyWithAction);
  }

  let response = await fetch(`/api/score${path}`, {
    method,
    credentials: "same-origin",
    cache: "no-store",
    headers,
    body: payload,
  });
  let data = await parseJson(response);

  // Transparently refresh CSRF once if expired
  if (method === "POST" && response.status === 403 && data.code === "CSRF_INVALID") {
    cachedCsrf = null;
    const freshCsrf = await ensureCsrf();
    if (freshCsrf) {
      response = await fetch(`/api/score${path}`, {
        method,
        credentials: "same-origin",
        cache: "no-store",
        headers: { ...headers, "X-CSRF-Token": freshCsrf },
        body: payload,
      });
      data = await parseJson(response);
    }
  }

  if (!response.ok) {
    throw new ApiError(
      String(data.error || "Something went wrong. Please try again."),
      response.status,
      typeof data.code === "string" ? data.code : undefined,
      data.lobby as LobbyView | undefined,
    );
  }
  return data as T;
}

export async function fetchPresets(): Promise<PresetInfo[]> {
  const data = await scoreRequest<{ presets: PresetInfo[] }>("/presets");
  return data.presets;
}

export async function fetchOpenLobbies(): Promise<OpenLobbySummary[]> {
  const data = await scoreRequest<{ lobbies: OpenLobbySummary[] }>("/lobbies/open");
  return data.lobbies;
}

export async function fetchLobby(ref: string): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(`/lobbies/${encodeURIComponent(ref)}`);
  return data.lobby;
}

export async function createLobby(body: Record<string, unknown>): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>("/lobbies", {
    method: "POST",
    body,
  });
  return data.lobby;
}

export async function joinLobby(ref: string, body: Record<string, unknown>): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/join`,
    { method: "POST", body },
  );
  return data.lobby;
}

export async function addOfflinePlayer(
  ref: string,
  name: string,
  teamId?: string,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/players`,
    { method: "POST", body: { name, ...(teamId ? { teamId } : {}) } },
  );
  return data.lobby;
}

export async function addTeam(ref: string, name: string): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/teams`,
    { method: "POST", body: { name } },
  );
  return data.lobby;
}

export async function renameColumn(
  ref: string,
  columnId: string,
  name: string,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/columns/${encodeURIComponent(columnId)}/rename`,
    { method: "POST", body: { name } },
  );
  return data.lobby;
}

export async function removeColumn(
  ref: string,
  columnId: string,
  expectedRevision?: number,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/columns/${encodeURIComponent(columnId)}/remove`,
    {
      method: "POST",
      body: expectedRevision !== undefined ? { expectedRevision } : {},
    },
  );
  return data.lobby;
}

export async function assignMemberTeam(
  ref: string,
  memberId: string,
  teamId: string,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/members/${encodeURIComponent(memberId)}/team`,
    { method: "POST", body: { teamId } },
  );
  return data.lobby;
}

export async function updateLobbySettings(
  ref: string,
  settings: { selfOnlyLock?: boolean },
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/settings`,
    { method: "POST", body: settings },
  );
  return data.lobby;
}

export async function addRound(
  ref: string,
  expectedRevision?: number,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/rounds`,
    {
      method: "POST",
      body: expectedRevision !== undefined ? { expectedRevision } : {},
    },
  );
  return data.lobby;
}

export async function deleteLastRound(
  ref: string,
  expectedRevision?: number,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/rounds/delete-last`,
    {
      method: "POST",
      body: expectedRevision !== undefined ? { expectedRevision } : {},
    },
  );
  return data.lobby;
}

export async function setRoundScore(
  ref: string,
  body: Record<string, unknown>,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/scores`,
    { method: "POST", body },
  );
  return data.lobby;
}

export async function adjustScore(
  ref: string,
  columnId: string,
  delta: number,
  round?: number,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/scores/adjust`,
    { method: "POST", body: { columnId, delta, ...(round ? { round } : {}) } },
  );
  return data.lobby;
}

export async function shootMoon(
  ref: string,
  round: number,
  columnId: string,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/shoot-moon`,
    { method: "POST", body: { round, columnId } },
  );
  return data.lobby;
}

export async function finishLobby(
  ref: string,
  expectedRevision?: number,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/finish`,
    {
      method: "POST",
      body: expectedRevision !== undefined ? { expectedRevision } : {},
    },
  );
  return data.lobby;
}

export async function leaveLobby(ref: string): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/leave`,
    { method: "POST", body: {} },
  );
  return data.lobby;
}

export async function closeLobby(
  ref: string,
  expectedRevision?: number,
): Promise<LobbyView> {
  const data = await scoreRequest<{ lobby: LobbyView }>(
    `/lobbies/${encodeURIComponent(ref)}/close`,
    {
      method: "POST",
      body: expectedRevision !== undefined ? { expectedRevision } : {},
    },
  );
  return data.lobby;
}

export async function fetchUserStats(): Promise<UserStatsResponse> {
  return scoreRequest<UserStatsResponse>("/stats");
}
