import { vi } from "vitest";

type Reply = { status?: number; body?: unknown };
type Handler = (req: { method: string; path: string; body: unknown; headers: Headers }) => Reply;

let handler: Handler = () => ({ status: 404, body: { code: "not_found", message: "no mock" } });

/** Testte backend yanıtlarını tanımlar. Çağrılan istekleri döndürür. */
export function mockApi(h: Handler) {
  const calls: { method: string; path: string; body: unknown; headers: Headers }[] = [];
  handler = (req) => {
    calls.push(req);
    return h(req);
  };
  return calls;
}

/** setupTests'te bir kez kurulur; openapi-fetch istemcisi fetch'i oluşturulurken yakalar. */
export function installFetchMock() {
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const req = input instanceof Request ? input : new Request(input, init);
    const text = await req.text();
    const reply = handler({
      method: req.method,
      path: new URL(req.url).pathname,
      body: text ? JSON.parse(text) : undefined,
      headers: req.headers,
    });
    const status = reply.status ?? 200;
    return new Response(status === 204 ? null : JSON.stringify(reply.body ?? {}), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;
}
