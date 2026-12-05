import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const ADMIN: User = { id: 1, email: "admin@x.edu", role: "admin", full_name: "Admin" };

type Rep = { id: number; message_id: number; status: string; reason: string | null; created_at: string; resolved_at: string | null };

function mockReports() {
  const reports: Rep[] = [
    { id: 1, message_id: 10, status: "open", reason: "Hakaret içeriyor", created_at: "2026-12-04T09:00:00", resolved_at: null },
    { id: 2, message_id: 11, status: "open", reason: null, created_at: "2026-12-04T10:00:00", resolved_at: null },
  ];
  const calls = mockApi(({ method, path, query, body }) => {
    if (path === "/api/v1/clubs")
      return { body: { items: [{ id: 3, name: "Yazılım Kulübü" }], total: 1, page: 1, size: 100 } };
    if (path === "/api/v1/admin/message-reports") {
      const items = reports.filter((r) => r.status === (query.get("status") ?? "open"));
      return { body: { items, total: items.length, page: 1, size: 20 } };
    }
    let m = path.match(/^\/api\/v1\/admin\/message-reports\/(\d+)\/review$/);
    if (m && method === "POST") {
      const r = reports.find((x) => x.id === Number(m![1]))!;
      return {
        body: {
          ...r,
          message: { id: r.message_id, receiver_club_id: 3, sender_name: "Ayşe", content: "Kaba bir mesaj", sent_at: "2026-12-04T08:00:00", is_hidden: false },
        },
      };
    }
    m = path.match(/^\/api\/v1\/admin\/message-reports\/(\d+)\/resolve$/);
    if (m && method === "POST") {
      const r = reports.find((x) => x.id === Number(m![1]))!;
      if (r.status !== "open") return { status: 409, body: { code: "already_decided", message: "x" } };
      r.status = (body as { action: string }).action === "hide" ? "hidden" : "dismissed";
      r.resolved_at = "2026-12-05T10:00:00";
      return { body: r };
    }
    return { status: 404 };
  });
  return { calls, reports };
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={ADMIN} />
    </MemoryRouter>,
  );
}

afterEach(() => vi.restoreAllMocks());

test("liste içeriği göstermez; İncele düğmesiyle açılır, sayfa açılışında review çağrılmaz", async () => {
  const { calls } = mockReports();
  renderAt("/system-admin/reports");
  expect(await screen.findByText("Report #1")).toBeInTheDocument();
  expect(screen.getByText("Hakaret içeriyor")).toBeInTheDocument();
  expect(screen.getByText("No reason given")).toBeInTheDocument();
  expect(screen.queryByText("Kaba bir mesaj")).not.toBeInTheDocument();
  expect(calls.some((c) => c.path.endsWith("/review"))).toBe(false);

  const item = screen.getByText("Report #1").closest("li")!;
  await userEvent.click(within(item).getByRole("button", { name: "Open message" }));
  expect(await within(item).findByText("Kaba bir mesaj")).toBeInTheDocument();
  expect(within(item).getByText(/From Ayşe to Yazılım Kulübü/)).toBeInTheDocument();
  expect(calls.filter((c) => c.path.endsWith("/review"))).toHaveLength(1);
});

test("gizle onayla çalışır ve kayıt Hidden sekmesine geçer; reddet", async () => {
  const { calls } = mockReports();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderAt("/system-admin/reports");
  const item = (await screen.findByText("Report #1")).closest("li")!;
  await userEvent.click(within(item).getByRole("button", { name: "Hide message" }));
  expect(await screen.findByText("The message was hidden.")).toBeInTheDocument();
  expect(calls.find((c) => c.path.endsWith("/1/resolve"))!.body).toEqual({ action: "hide" });
  expect(screen.queryByText("Report #1")).not.toBeInTheDocument();

  const item2 = screen.getByText("Report #2").closest("li")!;
  await userEvent.click(within(item2).getByRole("button", { name: "Dismiss report" }));
  expect(await screen.findByText("The report was dismissed.")).toBeInTheDocument();
  expect(await screen.findByText("No open reports.")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("tab", { name: "Hidden" }));
  expect(await screen.findByText("Report #1")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Hide message" })).not.toBeInTheDocument();
});

test("gizleme onayı iptal edilirse istek gitmez", async () => {
  const { calls } = mockReports();
  vi.spyOn(window, "confirm").mockReturnValue(false);
  renderAt("/system-admin/reports");
  const item = (await screen.findByText("Report #1")).closest("li")!;
  await userEvent.click(within(item).getByRole("button", { name: "Hide message" }));
  expect(calls.some((c) => c.path.endsWith("/resolve"))).toBe(false);
});

test("başka admin karar verdiyse already_decided gösterilir", async () => {
  const { reports } = mockReports();
  renderAt("/system-admin/reports");
  const item = (await screen.findByText("Report #2")).closest("li")!;
  reports[1].status = "dismissed";
  await userEvent.click(within(item).getByRole("button", { name: "Dismiss report" }));
  expect(await screen.findByRole("alert")).toBeInTheDocument();
});

test("menüde Message reports bağlantısı var", async () => {
  mockReports();
  renderAt("/system-admin/reports");
  expect(await screen.findByRole("link", { name: "Message reports" })).toHaveAttribute("aria-current", "page");
});
