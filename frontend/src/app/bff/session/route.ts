import { NextRequest } from "next/server";
import { isValidSessionId, SESSION_COOKIE, sessionCookie } from "../_session";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

function bootstrapSession(req: NextRequest): Response {
  const existing = req.cookies.get(SESSION_COOKIE)?.value;
  const headers = new Headers({
    "content-type": "application/json",
    "cache-control": "no-store",
  });

  if (!isValidSessionId(existing)) {
    const sid = crypto.randomUUID();
    headers.append("set-cookie", sessionCookie(sid));
  }

  return new Response(JSON.stringify({ initialized: true }), {
    status: 200,
    headers,
  });
}

export const GET = bootstrapSession;
export const POST = bootstrapSession;
