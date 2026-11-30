import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi, type MockRequest } from "./test/mockApi";

const ADMIN: User = { id: 1, email: "admin@x.edu", role: "admin", full_name: "Admin" };

const entry = (id: number, action: string, target_type: string, extra: Record<string, unknown> = {}) => ({
  id, actor_id: 1, actor_email: "admin@x.edu", action, target_type, target_id: 5,
  target_repr: "Yazılım Kulübü", ip_address: "10.0.0.1", created_at: "2026-11-30T05:48:34", ...extra,
});

function mockAudit() {
  const entries = [
    entry(1, "club.approve", "club"),
    entry(2, "student.delete", "student", { actor_id: 4, actor_email: "admin2@x.edu", target_repr: "s1@x.edu" }),
    entry(3, "future.thing", "widget", { actor_id: null, actor_email: null, ip_address: null }),
  ];
  return mockApi(({ path, query }) => {
    if (path !== "/api/v1/admin/audit-log") return { status: 404 };
    const items = entries.filter(
      (e) =>
        (!query.get("action") || e.action === query.get("action")) &&
        (!query.get("actor_id") || e.actor_id === Number(query.get("actor_id"))),
    );
    return { body: { items, total: items.length, page: 1, size: 50 } };
  });
}

const last = (calls: MockRequest[]) => calls.filter((c) => c.path === "/api/v1/admin/audit-log").at(-1)!.query;

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={ADMIN} />
    </MemoryRouter>,
  );
}

test("denetim kaydı: işlem adları, hedef, Türkiye saati, silinmiş hesap", async () => {
  mockAudit();
  renderAt("/system-admin/audit");
  expect(await screen.findByText("Club approved")).toBeInTheDocument();
  expect(screen.getByText("Club #5: Yazılım Kulübü")).toBeInTheDocument();
  const times = screen.getAllByText("Nov 30, 2026, 8:48 AM");
  expect(times).toHaveLength(3);
  expect(times[0].parentElement).toHaveTextContent("Nov 30, 2026, 8:48 AM · 10.0.0.1");
  // Bilinmeyen işlem ham adıyla gösterilir
  expect(screen.getByText("future.thing")).toBeInTheDocument();
  expect(screen.getByText("System or deleted account")).toBeInTheDocument();
  expect(screen.getByText("3 entries")).toBeInTheDocument();
});

test("filtreler backend'e gider; tarih Türkiye günü olarak UTC'ye çevrilir", async () => {
  const calls = mockAudit();
  renderAt("/system-admin/audit?from=2026-11-30&to=2026-11-30");
  await screen.findByText("Club approved");
  expect(last(calls).get("date_from")).toBe("2026-11-29T21:00:00");
  expect(last(calls).get("date_to")).toBe("2026-11-30T20:59:59");

  await userEvent.selectOptions(screen.getByLabelText("Action"), "student.delete");
  expect(await screen.findByText("1 entry")).toBeInTheDocument();
  expect(last(calls).get("action")).toBe("student.delete");

  await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(await screen.findByText("3 entries")).toBeInTheDocument();
  expect(last(calls).get("action")).toBeNull();
  expect(last(calls).get("date_from")).toBeNull();
});

test("kişiye göre filtre: e-postaya tıklayınca yalnız o kişinin işlemleri", async () => {
  const calls = mockAudit();
  renderAt("/system-admin/audit");
  await userEvent.click(await screen.findByRole("button", { name: "Show only actions by admin2@x.edu" }));
  expect(await screen.findByText("By admin2@x.edu")).toBeInTheDocument();
  expect(await screen.findByText("1 entry")).toBeInTheDocument();
  expect(last(calls).get("actor_id")).toBe("4");
});
