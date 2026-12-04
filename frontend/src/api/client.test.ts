import { afterEach, expect, test, vi } from "vitest";
import { busyRetry } from "./client";

type OnResponse = NonNullable<typeof busyRetry.onResponse>;
const onResponse = busyRetry.onResponse as OnResponse;

function busy(retryAfter = "1") {
  return new Response(JSON.stringify({ code: "server_busy" }), {
    status: 503,
    headers: { "Retry-After": retryAfter },
  });
}

function call(request: Request, response: Response) {
  return onResponse({ request, response } as Parameters<OnResponse>[0]);
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

test("yoğunlukta okuma isteği Retry-After kadar bekleyip bir kez yeniden denenir", async () => {
  vi.useFakeTimers();
  const fetchSpy = vi
    .spyOn(globalThis, "fetch")
    .mockResolvedValue(new Response("{}"));
  const pending = call(new Request("http://x.test/api/v1/clubs"), busy("2"));
  await vi.advanceTimersByTimeAsync(1999);
  expect(fetchSpy).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(1);
  const result = await pending;
  expect(result).toBeInstanceOf(Response);
  expect((result as Response).status).toBe(200);
  expect(fetchSpy).toHaveBeenCalledTimes(1);
  expect((fetchSpy.mock.calls[0][0] as Request).url).toBe("http://x.test/api/v1/clubs");
});

test("yazma istekleri ve Retry-After'sız 503 tekrarlanmaz", async () => {
  const fetchSpy = vi.spyOn(globalThis, "fetch");
  const post = new Request("http://x.test/api/v1/clubs", {
    method: "POST",
    body: "{}",
  });
  const plain = new Response("{}", { status: 503 });
  for (const [request, response] of [
    [post, busy()],
    [new Request("http://x.test/api/v1/clubs"), plain],
  ] as const) {
    expect(await call(request, response)).toBe(response);
  }
  expect(fetchSpy).not.toHaveBeenCalled();
});
