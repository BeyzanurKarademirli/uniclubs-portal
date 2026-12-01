import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi, type MockRequest } from "./test/mockApi";

const MANAGER: User = { id: 2, email: "yonetici@x.edu", role: "club_manager", full_name: "Yönetici", managed_club_id: 1 };
const page = <T,>(items: T[]) => ({ items, total: items.length, page: 1, size: 20 });

const CLUB = {
  id: 1, name: "Yazılım Kulübü", category: "Tech", description: "Kod", logo: null, is_active: true,
  is_approved: true, is_recruiting: false, is_core_team_recruiting: false, website_url: null,
  member_count: 2, is_member: false, manager_email: null,
};

type Ev = Record<string, unknown> & { id: number; title: string; is_approved: boolean };
const event = (id: number, title: string, extra: Partial<Ev> = {}): Ev => ({
  id, club_id: 1, title, description: "", location: "Salon A", event_date: "2026-12-20", event_time: "14:00:00",
  duration_minutes: 120, status: "upcoming", is_approved: true, max_participants: 50, image: null, gallery_url: null,
  average_rating: null, rating_count: 0, club_name: "Yazılım Kulübü", registered_count: 0, my_status: null,
  my_position: null, my_attended: null, ...extra,
});

function mockClub() {
  const club = { ...CLUB };
  const events: Ev[] = [event(7, "Hackathon"), event(8, "Git Atölyesi", { is_approved: false })];
  const members = [
    { student_id: 11, full_name: "Ayşe Yılmaz", department: "CS", status: "approved" },
    { student_id: 12, full_name: "Mehmet Kaya", department: "EE", status: "approved" },
  ];
  const apps = [
    { id: 5, club_id: 1, student_id: 13, department: "Design", status: "pending", applied_at: "2026-11-29T10:00:00", student_name: "Zeynep Demir", student_department: "CS" },
  ];
  const anns = [
    { id: 3, club_id: 1, title: "Tanışma", content: "Hoş geldiniz", announcement_type: "club", is_core_team: false, image: null, is_published: false, published_at: "2026-11-29T10:00:00" },
  ];
  const meetings = [
    { id: 4, club_id: 1, title: "Kasım toplantısı", meeting_date: "2026-11-20", content: "Plan", is_public: false, created_at: "2026-11-20T10:00:00" },
  ];
  const calls = mockApi(({ method, path, query, body }) => {
    if (path === "/api/v1/clubs/1" && method === "GET") return { body: club };
    if (path === "/api/v1/clubs/1" && method === "PATCH") {
      Object.assign(club, body);
      return { body: club };
    }
    if (path === "/api/v1/clubs/1/members") return { body: page(members) };
    if (path === "/api/v1/clubs/1/core-team/applications") {
      const st = query.get("status");
      return { body: page(st ? apps.filter((a) => a.status === st) : apps) };
    }
    let m = path.match(/^\/api\/v1\/core-team\/(\d+)\/(approve|reject)$/);
    if (m) {
      const a = apps.find((x) => x.id === Number(m![1]))!;
      a.status = m[2] === "approve" ? "approved" : "rejected";
      return { body: a };
    }
    m = path.match(/^\/api\/v1\/clubs\/1\/members\/(\d+)$/);
    if (m && method === "DELETE") {
      members.splice(members.findIndex((x) => x.student_id === Number(m![1])), 1);
      return { status: 204 };
    }
    if (path === "/api/v1/events" && method === "GET") {
      const st = query.get("status");
      return { body: page(events.filter((e) => !st || e.status === st)) };
    }
    if (path === "/api/v1/events" && method === "POST") {
      const b = body as Ev & { confirm_conflict: boolean };
      if (b.location === "Salon A" && !b.confirm_conflict)
        return { status: 409, body: { code: "event_conflict", message: "x", details: [{ id: 7, title: "Hackathon" }] } };
      const e = event(9, b.title, { ...b, is_approved: false, event_time: `${b.event_time}:00` });
      events.push(e);
      return { status: 201, body: e };
    }
    m = path.match(/^\/api\/v1\/events\/(\d+)$/);
    if (m && method === "PATCH") {
      const e = events.find((x) => x.id === Number(m![1]))!;
      Object.assign(e, body);
      return { body: e };
    }
    if (m && method === "DELETE") {
      events.splice(events.findIndex((x) => x.id === Number(m![1])), 1);
      return { status: 204 };
    }
    if (path.match(/^\/api\/v1\/events\/\d+\/image$/)) return { body: events[events.length - 1] };
    if (path === "/api/v1/announcements" && method === "GET") return { body: page(anns) };
    if (path === "/api/v1/announcements" && method === "POST") {
      const b = body as (typeof anns)[number];
      const a = { ...anns[0], ...b, id: 6, published_at: "2026-11-30T10:00:00" };
      anns.unshift(a);
      return { status: 201, body: a };
    }
    m = path.match(/^\/api\/v1\/announcements\/(\d+)$/);
    if (m && method === "PATCH") {
      const a = anns.find((x) => x.id === Number(m![1]))!;
      Object.assign(a, body);
      return { body: a };
    }
    if (path === "/api/v1/clubs/1/meetings" && method === "GET") return { body: page(meetings) };
    if (path === "/api/v1/clubs/1/meetings" && method === "POST") {
      const mt = { ...meetings[0], ...(body as object), id: 10 };
      meetings.unshift(mt);
      return { status: 201, body: mt };
    }
    m = path.match(/^\/api\/v1\/meetings\/(\d+)$/);
    if (m && method === "DELETE") {
      meetings.splice(meetings.findIndex((x) => x.id === Number(m![1])), 1);
      return { status: 204 };
    }
    return { status: 404, body: { code: "not_found", message: "no mock" } };
  });
  return { calls, club };
}

const lastBody = (calls: MockRequest[], method: string, path: string) =>
  calls.filter((c) => c.method === method && c.path === path).at(-1)?.body;

function renderAt(path: string, user: User = MANAGER) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

test("özet: sayılar, yaklaşan etkinlikler, üye alımını açma ve kulüp bilgisi", async () => {
  const { calls } = mockClub();
  renderAt("/club-admin");
  const stats = await screen.findByRole("region", { name: "Club statistics" });
  expect(await within(stats).findByRole("link", { name: /2\s*Members/ })).toHaveAttribute("href", "/club-admin/members");
  expect(within(stats).getByRole("link", { name: /1\s*Core team applications/ })).toBeInTheDocument();
  expect(within(stats).getByRole("link", { name: /1\s*Waiting for approval/ })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Hackathon" })).toBeInTheDocument();

  await userEvent.click(screen.getByRole("checkbox", { name: "Recruiting new members" }));
  expect(await screen.findByText("Member recruitment is open and announced.")).toBeInTheDocument();
  expect(lastBody(calls, "PATCH", "/api/v1/clubs/1")).toEqual({ is_recruiting: true });
  expect(screen.getByRole("checkbox", { name: "Recruiting new members" })).toBeChecked();

  await userEvent.type(screen.getByLabelText(/Website/), "https://kulup.edu");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText("Club details were saved.")).toBeInTheDocument();
  expect(lastBody(calls, "PATCH", "/api/v1/clubs/1")).toEqual({ description: "Kod", website_url: "https://kulup.edu" });
});

test("kulübü olmayan yönetici bilgi mesajı görür; öğrenci panele giremez", async () => {
  mockClub();
  const { unmount } = renderAt("/club-admin/events", { ...MANAGER, managed_club_id: null });
  expect(await screen.findByText("No club assigned")).toBeInTheDocument();
  unmount();
  renderAt("/club-admin", { id: 3, email: "o@x.edu", role: "student", full_name: "Ö" });
  expect(await screen.findByText("Access denied")).toBeInTheDocument();
});

test("üyeler: çekirdek ekip başvurusunu onaylama ve üye çıkarma", async () => {
  mockClub();
  renderAt("/club-admin/members");
  const app = (await screen.findByText("Zeynep Demir")).closest("li")!;
  expect(within(app).getByText(/Applied for Design · CS/)).toBeInTheDocument();
  await userEvent.click(within(app).getByRole("button", { name: "Approve Zeynep Demir" }));
  expect(await screen.findByText("Zeynep Demir was accepted to Design.")).toBeInTheDocument();
  expect(screen.getByText("No applications waiting for a decision.")).toBeInTheDocument();
  expect(screen.getByText("1 answered application")).toBeInTheDocument();

  const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
  await userEvent.click(screen.getByRole("button", { name: "Remove Mehmet Kaya" }));
  expect(await screen.findByText("Mehmet Kaya was removed from the club.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Remove Mehmet Kaya" })).not.toBeInTheDocument();
  confirm.mockRestore();
});

test("etkinlikler: onay bekleyen rozeti, çakışma uyarısı ve yine de kaydetme", async () => {
  const { calls } = mockClub();
  renderAt("/club-admin/events");
  const pending = (await screen.findByRole("link", { name: "Git Atölyesi" })).closest("li")!;
  expect(within(pending).getByText("Pending approval")).toBeInTheDocument();
  expect(within(pending).queryByRole("link", { name: "Attendance" })).not.toBeInTheDocument();
  const approved = screen.getByRole("link", { name: "Hackathon" }).closest("li")!;
  expect(within(approved).getByRole("link", { name: "Attendance" })).toHaveAttribute("href", "/club-admin/events/7/attendance");

  await userEvent.click(screen.getByRole("button", { name: "New event" }));
  const form = screen.getByRole("form", { name: "New event" });
  await userEvent.type(within(form).getByLabelText("Title"), "Python 101");
  await userEvent.type(within(form).getByLabelText("Location"), "Salon A");
  await userEvent.type(within(form).getByLabelText("Date"), "2026-12-20");
  await userEvent.type(within(form).getByLabelText("Start time"), "15:00");
  await userEvent.click(within(form).getByRole("button", { name: "Create event" }));
  const warning = await within(form).findByRole("alert");
  expect(warning).toHaveTextContent("Another approved event is at the same place and time");
  expect(warning).toHaveTextContent("Hackathon");

  await userEvent.click(within(warning).getByRole("button", { name: "Save anyway" }));
  expect(await screen.findByText('"Python 101" was created.')).toBeInTheDocument();
  expect(lastBody(calls, "POST", "/api/v1/events")).toMatchObject({
    title: "Python 101", location: "Salon A", event_date: "2026-12-20", event_time: "15:00",
    duration_minutes: 120, max_participants: 50, gallery_url: null, confirm_conflict: true,
  });
  expect(await screen.findByRole("link", { name: "Python 101" })).toBeInTheDocument();
});

test("etkinlik düzenleme (görselle) ve silme", async () => {
  const { calls } = mockClub();
  renderAt("/club-admin/events");
  await userEvent.click(await screen.findByRole("button", { name: "Edit Hackathon" }));
  const form = screen.getByRole("form", { name: "Edit Hackathon" });
  expect(within(form).getByLabelText("Start time")).toHaveValue("14:00");
  const cap = within(form).getByLabelText("Capacity");
  await userEvent.clear(cap);
  await userEvent.type(cap, "80");
  await userEvent.upload(within(form).getByLabelText(/Image/), new File(["x"], "afis.png", { type: "image/png" }));
  await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText('"Hackathon" was updated.')).toBeInTheDocument();
  // Yalnızca değişen alan gider (yer/saat gönderilmezse çakışma yeniden denetlenmez)
  expect(lastBody(calls, "PATCH", "/api/v1/events/7")).toEqual({ max_participants: 80, confirm_conflict: false });
  expect(lastBody(calls, "POST", "/api/v1/events/7/image")).toBe("multipart");

  const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
  await userEvent.click(screen.getByRole("button", { name: "Delete Git Atölyesi" }));
  expect(await screen.findByText('"Git Atölyesi" was deleted.')).toBeInTheDocument();
  confirm.mockRestore();
});

test("duyurular: taslak rozeti, yeni çekirdek ekip duyurusu, taslağı yayınlama", async () => {
  const { calls } = mockClub();
  renderAt("/club-admin/announcements");
  const draft = (await screen.findByText("Tanışma")).closest("li")!;
  expect(within(draft).getByText("Draft")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "New announcement" }));
  const form = screen.getByRole("form", { name: "New announcement" });
  await userEvent.type(within(form).getByLabelText("Title"), "Ekip alımı");
  await userEvent.type(within(form).getByLabelText("Text"), "Başvurular açık");
  await userEvent.selectOptions(within(form).getByLabelText("Type"), "core_team");
  await userEvent.click(within(form).getByRole("button", { name: "Save announcement" }));
  expect(await screen.findByText('"Ekip alımı" was published.')).toBeInTheDocument();
  expect(lastBody(calls, "POST", "/api/v1/announcements")).toEqual({
    title: "Ekip alımı", content: "Başvurular açık", announcement_type: "core_team", club_id: 1, is_published: true,
  });

  await userEvent.click(screen.getByRole("button", { name: "Edit Tanışma" }));
  const edit = screen.getByRole("form", { name: "Edit Tanışma" });
  expect(within(edit).queryByLabelText("Type")).not.toBeInTheDocument();
  await userEvent.click(within(edit).getByRole("checkbox", { name: /Publish now/ }));
  await userEvent.click(within(edit).getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText('"Tanışma" was updated.')).toBeInTheDocument();
  expect(lastBody(calls, "PATCH", "/api/v1/announcements/3")).toEqual({ title: "Tanışma", content: "Hoş geldiniz", is_published: true });
});

test("toplantı özetleri: gizli rozeti, ekleme ve silme", async () => {
  const { calls } = mockClub();
  renderAt("/club-admin/meetings");
  const row = (await screen.findByText("Kasım toplantısı")).closest("li")!;
  expect(within(row).getByText("Managers only")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "New meeting note" }));
  const form = screen.getByRole("form", { name: "New meeting note" });
  await userEvent.type(within(form).getByLabelText("Title"), "Aralık toplantısı");
  await userEvent.type(within(form).getByLabelText("Meeting date"), "2026-12-01");
  await userEvent.click(within(form).getByRole("button", { name: "Save note" }));
  expect(await screen.findByText('"Aralık toplantısı" was saved.')).toBeInTheDocument();
  expect(lastBody(calls, "POST", "/api/v1/clubs/1/meetings")).toEqual({
    title: "Aralık toplantısı", meeting_date: "2026-12-01", content: "", is_public: true,
  });

  const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
  await userEvent.click(screen.getByRole("button", { name: "Delete Kasım toplantısı" }));
  expect(await screen.findByText('"Kasım toplantısı" was deleted.')).toBeInTheDocument();
  confirm.mockRestore();
});
