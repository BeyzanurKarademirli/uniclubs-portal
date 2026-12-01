import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const ADMIN: User = { id: 1, email: "admin@x.edu", role: "admin", full_name: "Admin" };
const page = <T,>(items: T[]) => ({ items, total: items.length, page: 1, size: 100 });
const club = (id: number, name: string, extra: Record<string, unknown> = {}) => ({
  id, name, category: "Tech", description: "", logo: null, is_active: true, is_approved: true,
  is_recruiting: false, is_core_team_recruiting: false, website_url: null, member_count: 0, is_member: false,
  manager_email: `m${id}@x.edu` as string | null, ...extra,
});

function mockAdmin() {
  const clubs = [club(1, "Yazılım Kulübü"), club(2, "Satranç Kulübü", { is_approved: false })];
  const events = [{ id: 7, title: "Hackathon", club_id: 1, event_date: "2026-12-20", event_time: "10:00:00" }];
  const calls = mockApi(({ method, path, body }) => {
    if (path === "/api/v1/admin/stats")
      return {
        body: {
          users: { total: 8, students: 5, club_managers: 2, admins: 1 },
          clubs: { total: 2, approved: 1, pending: 1 },
          events: { total: 4, approved: 3, pending: events.length },
          registrations: 6, attendances: 4, certificates: 4,
          recent_registrations: [{ student: "Ayşe", event: "Hackathon", registered_at: "2026-11-30T06:00:00" }],
        },
      };
    if (path === "/api/v1/admin/pending")
      return { body: { clubs: clubs.filter((c) => !c.is_approved).map(({ id, name, category }) => ({ id, name, category })), events } };
    if (path === "/api/v1/clubs" && method === "GET") return { body: page(clubs) };
    if (path === "/api/v1/clubs" && method === "POST") {
      const b = body as { name: string; manager_email: string };
      if (b.name === "Yazılım Kulübü") return { status: 409, body: { code: "duplicate_club", message: "x" } };
      const c = club(3, b.name);
      clubs.push(c);
      return { status: 201, body: c };
    }
    let m = path.match(/^\/api\/v1\/events\/(\d+)\/(approve|reject)$/);
    if (m) {
      events.splice(events.findIndex((e) => e.id === Number(m![1])), 1);
      return m[2] === "approve" ? { body: {} } : { status: 204 };
    }
    m = path.match(/^\/api\/v1\/clubs\/(\d+)\/approve$/);
    if (m) {
      clubs.find((c) => c.id === Number(m![1]))!.is_approved = true;
      return { body: {} };
    }
    m = path.match(/^\/api\/v1\/clubs\/(\d+)\/manager$/);
    if (m && method === "PATCH") {
      const c = clubs.find((x) => x.id === Number(m![1]))!;
      c.manager_email = (body as { email: string }).email;
      return { body: c };
    }
    m = path.match(/^\/api\/v1\/clubs\/(\d+)$/);
    if (m && method === "PATCH") {
      const c = clubs.find((x) => x.id === Number(m![1]))!;
      Object.assign(c, body);
      return { body: c };
    }
    if (m && method === "DELETE") {
      clubs.splice(clubs.findIndex((c) => c.id === Number(m![1])), 1);
      return { status: 204 };
    }
    return { status: 404 };
  });
  return calls;
}

function renderAt(path: string, user: User = ADMIN) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

test("genel bakış: sayılar, onay bekleyen etkinliği onaylama, son kayıtlar", async () => {
  mockAdmin();
  renderAt("/system-admin");
  const stats = await screen.findByRole("region", { name: "System statistics" });
  expect(within(stats).getByText("Students")).toBeInTheDocument();
  expect(within(stats).getByText("5")).toBeInTheDocument();
  expect(screen.getByText("Ayşe")).toBeInTheDocument();
  const item = (await screen.findByRole("link", { name: "Hackathon" })).closest("li")!;
  expect(within(item).getByText(/Yazılım Kulübü · 2026-12-20 · 10:00/)).toBeInTheDocument();
  await userEvent.click(within(item).getByRole("button", { name: "Approve" }));
  expect(await screen.findByText('"Hackathon" was approved and published.')).toBeInTheDocument();
  expect(screen.getByText("No events waiting for approval.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "1 club needs review" })).toHaveAttribute("href", "/system-admin/clubs");
});

test("etkinlik onayları: gerekçeyle reddetme backend'e gider", async () => {
  const calls = mockAdmin();
  renderAt("/system-admin/events");
  const item = (await screen.findByRole("link", { name: "Hackathon" })).closest("li")!;
  await userEvent.click(within(item).getByRole("button", { name: "Reject" }));
  await userEvent.type(within(item).getByLabelText("Reason (sent to the club manager)"), "Tarih çakışıyor");
  await userEvent.click(within(item).getByRole("button", { name: "Reject event" }));
  expect(await screen.findByText('"Hackathon" was rejected.')).toBeInTheDocument();
  expect(calls.find((c) => c.path === "/api/v1/events/7/reject")?.body).toEqual({ reason: "Tarih çakışıyor" });
});

test("kulüpler: onaysız kulübü onaylar, yeni kulüp ekler, çakışan adı bildirir, siler", async () => {
  const calls = mockAdmin();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderAt("/system-admin/clubs");
  const chess = (await screen.findByRole("link", { name: "Satranç Kulübü" })).closest("li")!;
  expect(within(chess).getByText("Pending approval")).toBeInTheDocument();
  await userEvent.click(within(chess).getByRole("button", { name: "Approve" }));
  expect(await screen.findByText('"Satranç Kulübü" was approved.')).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "Add club" }));
  await userEvent.type(screen.getByLabelText("Club name"), "Yazılım Kulübü");
  await userEvent.type(screen.getByLabelText("Email"), "y@x.edu");
  await userEvent.type(screen.getByLabelText("Initial password"), "Baslangic123");
  await userEvent.click(screen.getByRole("button", { name: "Create club" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("A club with this name or manager email already exists.");

  const name = screen.getByLabelText("Club name");
  await userEvent.clear(name);
  await userEvent.type(name, "Fotoğraf Kulübü");
  await userEvent.click(screen.getByRole("button", { name: "Create club" }));
  expect(await screen.findByText('"Fotoğraf Kulübü" was created. Manager account: y@x.edu.')).toBeInTheDocument();
  expect(calls.filter((c) => c.method === "POST" && c.path === "/api/v1/clubs").at(-1)?.body).toMatchObject({
    name: "Fotoğraf Kulübü", category: "General", website_url: null, manager_email: "y@x.edu",
  });
  expect(screen.getByRole("link", { name: "Fotoğraf Kulübü" })).toBeInTheDocument();

  const photo = screen.getByRole("link", { name: "Fotoğraf Kulübü" }).closest("li")!;
  await userEvent.click(within(photo).getByRole("button", { name: "Delete" }));
  expect(await screen.findByText('"Fotoğraf Kulübü" was deleted.')).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Fotoğraf Kulübü" })).not.toBeInTheDocument();
});

test("öğrenci ve kulüp yöneticisi sistem paneline giremez", async () => {
  mockAdmin();
  const { unmount } = renderAt("/system-admin", { id: 2, email: "s@x.edu", role: "student", full_name: "S" });
  expect(await screen.findByRole("heading", { name: "Access denied" })).toBeInTheDocument();
  unmount();
  renderAt("/system-admin/clubs", { id: 3, email: "m@x.edu", role: "club_manager", full_name: "M" });
  expect(await screen.findByRole("heading", { name: "Access denied" })).toBeInTheDocument();
});

test("kulüpler: pasifleştirme, yönetici devri, düzenleme ve kayıtlı hesapla kulüp ekleme", async () => {
  const calls = mockAdmin();
  renderAt("/system-admin/clubs");
  const soft = (await screen.findByRole("link", { name: "Yazılım Kulübü" })).closest("li")!;
  expect(within(soft).getByText("Manager: m1@x.edu", { exact: false })).toBeInTheDocument();

  await userEvent.click(within(soft).getByRole("button", { name: "Deactivate" }));
  expect(await screen.findByText('"Yazılım Kulübü" was deactivated. It is hidden from students.')).toBeInTheDocument();
  expect(calls.find((c) => c.method === "PATCH" && c.path === "/api/v1/clubs/1")?.body).toEqual({ is_active: false });
  expect(within(soft).getByRole("button", { name: "Activate" })).toBeInTheDocument();

  await userEvent.click(within(soft).getByRole("button", { name: "Change manager" }));
  await userEvent.type(within(soft).getByLabelText("New manager's email"), "yeni@x.edu");
  await userEvent.click(within(soft).getByRole("button", { name: "Assign manager" }));
  expect(await screen.findByText('yeni@x.edu now manages "Yazılım Kulübü".')).toBeInTheDocument();
  expect(within(soft).getByText("Manager: yeni@x.edu", { exact: false })).toBeInTheDocument();

  await userEvent.click(within(soft).getByRole("button", { name: "Edit" }));
  const desc = within(soft).getByLabelText("Description");
  await userEvent.type(desc, "Kod");
  await userEvent.click(within(soft).getByRole("button", { name: "Save" }));
  expect(await screen.findByText('"Yazılım Kulübü" was updated.')).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "Add club" }));
  await userEvent.click(screen.getByRole("checkbox", { name: "Use an existing account" }));
  expect(screen.queryByLabelText("Initial password")).not.toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Club name"), "Müzik Kulübü");
  await userEvent.type(screen.getByLabelText("Email"), "ogrenci@x.edu");
  await userEvent.click(screen.getByRole("button", { name: "Create club" }));
  await screen.findByRole("link", { name: "Müzik Kulübü" });
  expect(calls.filter((c) => c.method === "POST" && c.path === "/api/v1/clubs").at(-1)?.body).toMatchObject({
    manager_email: "ogrenci@x.edu",
    manager_password: null,
  });
});
