import { vi } from "vitest";

type Reply = { status?: number; body?: unknown };
export type MockRequest = {
  method: string;
  path: string;
  query: URLSearchParams;
  body: unknown;
  headers: Headers;
};
type Handler = (req: MockRequest) => Reply;

let handler: Handler = () => ({ status: 404, body: { code: "not_found", message: "no mock" } });

/** Testte backend yanıtlarını tanımlar. Çağrılan istekleri döndürür. */
export function mockApi(h: Handler) {
  const calls: MockRequest[] = [];
  handler = (req) => {
    calls.push(req);
    return h(req);
  };
  return calls;
}

/** JSON gövde nesneye çevrilir; görsel yüklemede (multipart) "multipart" döner. */
function parseBody(text: string, contentType: string | null): unknown {
  if (!text) return undefined;
  if (contentType?.startsWith("multipart/")) return "multipart";
  return JSON.parse(text);
}

/** setupTests'te bir kez kurulur; openapi-fetch istemcisi fetch'i oluşturulurken yakalar. */
export function installFetchMock() {
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const req = input instanceof Request ? input : new Request(input, init);
    const text = await req.text();
    const url = new URL(req.url);
    const reply = handler({
      method: req.method,
      path: url.pathname,
      query: url.searchParams,
      body: parseBody(text, req.headers.get("content-type")),
      headers: req.headers,
    });
    const status = reply.status ?? 200;
    return new Response(status === 204 ? null : JSON.stringify(reply.body ?? {}), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;
}
