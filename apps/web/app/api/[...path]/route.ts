/**
 * Same-origin proxy: browser -> /api/* -> FastAPI.
 * On Railway the API has no public domain; API_INTERNAL_URL points at its private
 * address (http://${{api.RAILWAY_PRIVATE_DOMAIN}}:${{api.PORT}}). Read at request
 * time, so it does not need to exist at build time.
 * Note: no websocket support. /syncs/live needs a different path when it's built.
 */
import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";

const HOP_BY_HOP = ["host", "connection", "content-length", "transfer-encoding", "accept-encoding", "expect", "keep-alive", "upgrade"];

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const base = (process.env.API_INTERNAL_URL ?? "http://localhost:8000").replace(/\/$/, "");
  let host = "";
  try { host = new URL(base).hostname; } catch {}
  if (!host) {
    return Response.json({
      detail: `API_INTERNAL_URL is "${base}", which has no host. On Railway, a \${{service.VAR}} reference ` +
        `resolves to empty when no service has that name: rename the API service to "api", or set ` +
        `API_INTERNAL_URL to the literal private address, e.g. http://<api-service>.railway.internal:8000`,
    }, { status: 500 });
  }
  const url = `${base}/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;

  const headers = new Headers(req.headers);
  HOP_BY_HOP.forEach((h) => headers.delete(h));

  const hasBody = !["GET", "HEAD"].includes(req.method);
  try {
    const res = await fetch(url, {
      method: req.method,
      headers,
      body: hasBody ? req.body : undefined,
      // @ts-expect-error: Node fetch needs duplex for streaming request bodies
      duplex: hasBody ? "half" : undefined,
      redirect: "manual",
      cache: "no-store",
    });
    const out = new Headers(res.headers);
    ["content-encoding", "content-length", "transfer-encoding", "connection"].forEach((h) => out.delete(h));
    return new Response(res.body, { status: res.status, headers: out });
  } catch (e) {
    return Response.json({ detail: `API unreachable at ${base}: ${(e as Error).message}` }, { status: 502 });
  }
}

export { proxy as GET, proxy as POST, proxy as PUT, proxy as PATCH, proxy as DELETE };
