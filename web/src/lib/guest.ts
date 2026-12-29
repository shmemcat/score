const TOKEN_KEY = "score_guest_token";
const NAME_KEY = "score_display_name";
const GUEST_TOKEN_RE = /^[A-Za-z0-9_-]{16,90}$/;

let memoryGuestToken: string | null = null;

function generateRandomToken(): string {
  const bytes = new Uint8Array(24);
  if (typeof crypto !== "undefined" && crypto.getRandomValues) {
    crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i++) {
      bytes[i] = Math.floor(Math.random() * 256);
    }
  }
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function getGuestToken(): string {
  try {
    const existing = localStorage.getItem(TOKEN_KEY);
    if (existing && GUEST_TOKEN_RE.test(existing)) {
      memoryGuestToken = existing;
      return existing;
    }
    const fresh = generateRandomToken();
    localStorage.setItem(TOKEN_KEY, fresh);
    memoryGuestToken = fresh;
    return fresh;
  } catch {
    if (!memoryGuestToken || !GUEST_TOKEN_RE.test(memoryGuestToken)) {
      memoryGuestToken = generateRandomToken();
    }
    return memoryGuestToken;
  }
}

export function getSavedDisplayName(): string {
  try {
    return localStorage.getItem(NAME_KEY) || "";
  } catch {
    return "";
  }
}

export function saveDisplayName(name: string): void {
  const cleaned = name.trim();
  if (!cleaned) return;
  try {
    localStorage.setItem(NAME_KEY, cleaned);
  } catch {
    // Ignore storage errors
  }
}
