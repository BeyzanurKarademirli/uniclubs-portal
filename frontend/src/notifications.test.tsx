import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const ME: User = { id: 7, email: "a@x.edu", role: "student", full_name: "Ayşe" };

type N = { id: number; type: string; title: string; body: string; url: string; is_read: boolean; created_at: string };

function mockNotifications() {
  const items: N[] = [
    { id: 1, type: "waitlist_promoted", title: "Bekleme listesinden kayda geçtiniz", body: "Git Atölyesi", url: "/events/3", is_read: false, created_at: "2026-11-30T08:00:00Z" },
    { id: 2, type: "team_request", title: "Yeni katılma isteği", body: "", url: "https://evil.example.com", is_read: false, created_at: "2026-11-29T08:00:00Z" },
    { id: 3, type: "event_reminder", title: "Yarın etkinlik var", body: "", url: "/events/1", is_read: true, created_at: "2026-11-28T08:00:00Z" },
  ];
  let email = true;
  const calls = mockApi(({ method, path, query, body }) => {
    if (path === "/api/v1/notifications" && method === "GET") {
      const list = query.get("unread_only") === "true" ? items.filter((n) => !n.is_read) : items;
      return { body: { items: list, total: list.length, unread: items.filter((n) => !n.is_read).length, page: 1, size: 20 } };
    }
    const m = path.match(/^\/api\/v1\/notifications\/(\d+)\/read$/);
    if (m && method === "PATCH") {
      const n = items.find((x) => x.id === Number(m[1]))!;
      n.is_read = true;
      return { body: n };
    }
    if (path === "/api/v1/notifications/read-all") {
      items.forEach((n) => (n.is_read = true));
      return { status: 204 };
    }
    if (path === "/api/v1/notifications/settings") {
      if (method === "PUT") email = (body as { email_enabled: boolean }).email_enabled;
      return { body: { email_enabled: email } };
    }
    if (path === "/api/v1/events/3") return { status: 404, body: { code: "not_found", message: "x" } };
    return { status: 404 };
  });
  return calls;
}

function renderAt(path: string, user: User | null = ME) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

test("zil okunmamış sayısını gösterir; ziyaretçide zil yok", async () => {
  mockNotifications();
  const { unmount } = renderAt("/");
  expect(await screen.findByRole("link", { name: "Notifications, 2 unread" })).toHaveAttribute("href", "/notifications");
  unmount();
  renderAt("/", null);
  await screen.findByRole("heading", { name: "Welcome to UniClubs" });
  expect(screen.queryByRole("link", { name: /^Notifications/ })).not.toBeInTheDocument();
});

test("liste: okunmamışlar işaretli; tıklayınca okundu olur ve iç bağlantıya gidilir, zil güncellenir", async () => {
  const calls = mockNotifications();
  renderAt("/notifications");
  const item = await screen.findByRole("button", { name: /Bekleme listesinden kayda geçtiniz/ });
  expect(item).toHaveClass("notif--unread");
  expect(within(item).getByText("Unread:")).toBeInTheDocument();
  await userEvent.click(item);
  expect(calls.some((c) => c.method === "PATCH" && c.path === "/api/v1/notifications/1/read")).toBe(true);
  expect(await screen.findByText("This event could not be found.")).toBeInTheDocument(); // /events/3'e gidildi
  expect(await screen.findByRole("link", { name: "Notifications, 1 unread" })).toBeInTheDocument();
});

test("dış adresli bildirim yönlendirmez (açık yönlendirme yok), sadece okundu olur", async () => {
  mockNotifications();
  renderAt("/notifications");
  await userEvent.click(await screen.findByRole("button", { name: /Yeni katılma isteği/ }));
  await waitFor(() => expect(screen.getByRole("button", { name: /Yeni katılma isteği/ })).not.toHaveClass("notif--unread"));
  expect(screen.getByRole("heading", { name: "Notifications" })).toBeInTheDocument();
});

test("okunmamış sekmesi, tümünü okundu yap ve boş durum", async () => {
  mockNotifications();
  renderAt("/notifications");
  await userEvent.click(await screen.findByRole("tab", { name: "Unread (2)" }));
  expect(await screen.findByRole("button", { name: /Yeni katılma isteği/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Yarın etkinlik var/ })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Mark all as read" }));
  expect(await screen.findByText("You're all caught up.")).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Notifications" })).toBeInTheDocument();
});

test("e-posta bildirim ayarı açılıp kapatılır", async () => {
  const calls = mockNotifications();
  renderAt("/notifications");
  const box = await screen.findByRole("checkbox", { name: "Also send notifications by email" });
  expect(box).toBeChecked();
  await userEvent.click(box);
  await waitFor(() => expect(box).not.toBeChecked());
  expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ email_enabled: false });
});
