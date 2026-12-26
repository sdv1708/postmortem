// Forward same-origin requests with the server-side API token.

import { NextRequest } from "next/server";
import {
  isValidSessionId,
  SESSION_COOKIE,
  SESSION_REQUIRED_HEADER,
} from "../_session";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const API_ORIGIN = (process.env.POSTMORTEM_API_ORIGIN ?? "http://localhost:8000").replace(
  /\/$/,
  "",
);
const API_TOKEN = process.env.POSTMORTEM_API_TOKEN ?? "";

// Each server instance keeps its own mutation limit per IP.
const RATE_LIMIT_WINDOW_MS = 60_000;
const DEFAULT_MAX_MUTATIONS = 30;

// Server-only override. The e2e suite sends more than 30 mutations a minute from one
// IP, so the e2e stack raises the limit. A missing or invalid value keeps the default.
function maxMutationsFromEnv(raw: string | undefined): number {
  const parsed = Number(raw);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : DEFAULT_MAX_MUTATIONS;
}

const RATE_LIMIT_MAX_MUTATIONS = maxMutationsFromEnv(process.env.POSTMORTEM_BFF_RATE_LIMIT);
const rateBuckets = new Map<string, { count: number; resetAt: number }>();

function rateLimited(ip: string): boolean {
  const now = Date.now();
  const bucket = rateBuckets.get(ip);
  if (!bucket || now >= bucket.resetAt) {
    rateBuckets.set(ip, { count: 1, resetAt: now + RATE_LIMIT_WINDOW_MS });
    return false;
  }
  bucket.count += 1;
  return bucket.count > RATE_LIMIT_MAX_MUTATIONS;
}

function clientIp(req: NextRequest): string {
  const forwarded = req.headers.get("x-forwarded-for");
  if (forwarded) {
    return forwarded.split(",")[0]!.trim();
  }
  return req.headers.get("x-real-ip") ?? "unknown";
}

function jsonError(status: number, detail: string): Response {
  return new Response(JSON.stringify({ detail }), {
    status,
    headers: { "content-type": "application/json" },
  });
}

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }): Promise<Response> {
  const method = req.method.toUpperCase();

  const sid = req.cookies.get(SESSION_COOKIE)?.value;
  if (!isValidSessionId(sid)) {
    return new Response(JSON.stringify({ detail: "Workspace session not initialized" }), {
      status: 401,
      headers: {
        "content-type": "application/json",
        "cache-control": "no-store",
        [SESSION_REQUIRED_HEADER]: "1",
      },
    });
  }

  if (method !== "GET" && rateLimited(clientIp(req))) {
    return jsonError(429, "rate limit exceeded, retry shortly");
  }

  const { path } = await ctx.params;
  // Next.js decodes each segment, so a name with # or ? must be encoded again.
  const target = `${API_ORIGIN}/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;

  const headers = new Headers();
  headers.set("content-type", "application/json");
  headers.set("x-postmortem-session", sid);
  if (API_TOKEN) {
    headers.set("authorization", `Bearer ${API_TOKEN}`);
  }

  const body = method === "GET" || method === "HEAD" ? undefined : await req.text();

  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method,
      headers,
      body: body && body.length > 0 ? body : undefined,
      cache: "no-store",
    });
  } catch {
    return jsonError(502, "upstream backend unreachable");
  }

  // Preserve the upstream status and error body for the browser client.
  const outHeaders = new Headers();
  const contentType = upstream.headers.get("content-type");
  if (contentType) {
    outHeaders.set("content-type", contentType);
  }
  if (upstream.status === 204) {
    return new Response(null, { status: 204, headers: outHeaders });
  }
  const payload = await upstream.arrayBuffer();
  return new Response(payload, { status: upstream.status, headers: outHeaders });
}

export const GET = proxy;
export const POST = proxy;
export const PATCH = proxy;
export const PUT = proxy;
export const DELETE = proxy;
