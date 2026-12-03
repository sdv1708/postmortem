export const SESSION_COOKIE = "pm_sid";
export const SESSION_REQUIRED_HEADER = "x-postmortem-session-required";

// Accept UUIDs and URL-safe opaque tokens; reject empty, whitespace, or malformed values.
const SESSION_ID_RE = /^[A-Za-z0-9_-]{16,128}$/;

export function isValidSessionId(sid: string | undefined | null): sid is string {
  return typeof sid === "string" && SESSION_ID_RE.test(sid);
}

export function sessionCookie(sid: string): string {
  const secure = process.env.NODE_ENV === "production" ? "; Secure" : "";
  return `${SESSION_COOKIE}=${sid}; Path=/; HttpOnly; SameSite=Lax; Max-Age=31536000${secure}`;
}
