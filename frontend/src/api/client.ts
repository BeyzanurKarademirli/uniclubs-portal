import createClient, { type Middleware } from "openapi-fetch";
import type { components, paths } from "./schema";

// Tipler backend/openapi.json'dan üretilir: `npm run gen:api`.
export type Schemas = components["schemas"];

const SAFE_METHODS = ["GET", "HEAD", "OPTIONS"];

function readCookie(name: string): string | null {
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
}

/** Çerez oturumunda yazma isteklerine CSRF başlığı eklenir (backend: X-CSRF-Token). */
const csrf: Middleware = {
  onRequest({ request }) {
    if (!SAFE_METHODS.includes(request.method)) {
      const token = readCookie("csrf_token");
      if (token) request.headers.set("X-CSRF-Token", token);
    }
    return request;
  },
};

/** Oturum süresi dolunca (401) yayınlanan olay; AuthContext dinler ve kullanıcıyı çıkarır. */
export const SESSION_EXPIRED_EVENT = "uniclubs:session-expired";

/**
 * Global 401: oturum gerektiren bir istek 401 dönerse oturum düşmüştür. Giriş/kayıt ve
 * /users/me kendi 401'ini zaten işler (yanlış parola, ilk açılış), onlar olay yaymaz.
 */
const sessionGuard: Middleware = {
  onResponse({ request, response }) {
    if (response.status === 401) {
      const path = new URL(request.url).pathname;
      if (!path.startsWith("/api/v1/auth/") && path !== "/api/v1/users/me") {
        window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
      }
    }
    return response;
  },
};

/** Retry-After için bekleme üst sınırı (ms): kullanıcı ekranı uzun süre boş beklemesin. */
const MAX_RETRY_WAIT_MS = 5000;

/**
 * Sunucu yoğun (503 `server_busy` + Retry-After): yalnızca okuma isteği (GET/HEAD) bir kez,
 * Retry-After kadar (en çok 5 sn) bekleyip yeniden denenir. Yazma istekleri tekrarlanmaz:
 * kullanıcı hatayı görür ve kendisi yeniden dener. Yeniden deneme doğrudan `fetch` ile
 * yapılır (ara katmanlardan geçmez), bu yüzden döngüye girmez; özel başlık eklenmez ki
 * farklı kökenli kurulumda CORS ön kontrolü gerekmesin.
 */
export const busyRetry: Middleware = {
  async onResponse({ request, response }) {
    const retryAfter = Number(response.headers.get("Retry-After"));
    if (
      response.status !== 503 ||
      !(retryAfter > 0) ||
      !["GET", "HEAD"].includes(request.method)
    ) {
      return response;
    }
    await new Promise((resolve) =>
      setTimeout(resolve, Math.min(retryAfter * 1000, MAX_RETRY_WAIT_MS)),
    );
    return fetch(new Request(request));
  },
};

// Aynı köken: geliştirmede Vite proxy'si, demoda backend ön yüzü kendisi sunar.
export const api = createClient<paths>({
  baseUrl: typeof window !== "undefined" ? window.location.origin : "",
  credentials: "include",
});
api.use(csrf, sessionGuard, busyRetry);

/** Backend hata gövdesi: {code, message, details}. */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    /** Ek bilgi (ör. event_conflict: çakışan etkinlikler [{id, title}]). */
    public details: unknown = null,
  ) {
    super(message);
  }
}

interface ApiResult<T> {
  data?: T;
  error?: unknown;
  response: Response;
}

/** openapi-fetch sonucunu veriye çevirir; hata varsa ApiError fırlatır. */
export function unwrap<T>(result: ApiResult<T>): T {
  if (result.error !== undefined || !result.response.ok) {
    const body = (result.error ?? {}) as { code?: string; message?: string; details?: unknown };
    throw new ApiError(
      result.response.status,
      body.code ?? `http_${result.response.status}`,
      body.message ?? result.response.statusText,
      body.details ?? null,
    );
  }
  return result.data as T;
}

/** Görsel yükleme (multipart, alan adı "file"); etkinlik ve duyuru görselleri, kulüp logosu. */
export async function uploadImage(
  kind: "events" | "announcements" | "clubs",
  id: number,
  file: File,
) {
  const body = new FormData();
  body.append("file", file);
  if (kind === "clubs")
    return unwrap(
      await api.POST("/api/v1/clubs/{club_id}/logo", {
        params: { path: { club_id: id } },
        body: body as unknown as { file: string },
      }),
    );
  if (kind === "events")
    return unwrap(
      await api.POST("/api/v1/events/{event_id}/image", {
        params: { path: { event_id: id } },
        body: body as unknown as { file: string },
      }),
    );
  return unwrap(
    await api.POST("/api/v1/announcements/{ann_id}/image", {
      params: { path: { ann_id: id } },
      body: body as unknown as { file: string },
    }),
  );
}
