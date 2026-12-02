import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const STUDENT: User = { id: 7, email: "s@x.edu", role: "student", full_name: "Öğrenci" };

const CLUB = {
  id: 4,
  name: "Yazılım Kulübü",
  category: "Tech",
  description: "Yazılım ve proje geliştirme",
  logo: null,
  is_active: true,
  is_approved: true,
  is_recruiting: true,
  is_core_team_recruiting: true,
  website_url: "https://yazilim.example.edu",
  member_count: 12,
  is_member: null as boolean | null,
  manager_email: null,
};

const EVENT = {
  id: 9,
  club_id: 4,
  title: "Git Atölyesi",
  description: "",
  location: "Lab 2",
  event_date: "2026-12-12",
  event_time: "13:30:00",
  duration_minutes: 60,
  status: "upcoming",
  is_approved: true,
  max_participants: 20,
  image: null,
  gallery_url: null,
  average_rating: null,
  rating_count: 0,
};

const page = <T,>(items: T[]) => ({ items, total: items.length, page: 1, size: 100 });

function renderAt(path: string, user: User | null) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

/** Üyelik ve başvuru durumunu tutan küçük sahte backend. */
function mockClubBackend(opts: { club?: Partial<typeof CLUB>; member?: boolean } = {}) {
  const club = { ...CLUB, ...opts.club };
  let member = opts.member ?? false;
  const apps: { id: number; club_id: number; club_name: string; department: string; status: string; applied_at: string }[] = [];
  const calls = mockApi(({ method, path, query, body }) => {
    // Üyelik kulüp yanıtında gelir (is_member); giriş yoksa null
    if (path === "/api/v1/clubs/4") return { body: { ...club, is_member: member } };
    if (path === "/api/v1/clubs/4/meetings")
      return {
        body: page([
          { id: 2, club_id: 4, title: "Dönem planı", meeting_date: "2026-11-10", content: "Hedefler", is_public: true, created_at: "" },
        ]),
      };
    if (path === "/api/v1/clubs/99") return { status: 404, body: { code: "not_found", message: "x" } };
    if (path === "/api/v1/events")
      return { body: page(query.get("club_id") === "4" ? [EVENT] : []) };
    if (path === "/api/v1/students/me/core-team-applications")
      return { body: page(apps.filter((a) => String(a.club_id) === query.get("club_id"))) };
    if (method === "POST" && path === "/api/v1/clubs/4/join") {
      member = true;
      return { status: 201, body: { status: "approved" } };
    }
    if (method === "DELETE" && path === "/api/v1/clubs/4/membership") {
      member = false;
      return { status: 204 };
    }
    if (method === "POST" && path === "/api/v1/clubs/4/core-team/apply") {
      const department = (body as { department: string }).department;
      apps.push({ id: 1, club_id: 4, club_name: club.name, department, status: "pending", applied_at: "" });
      return { status: 201, body: {} };
    }
    return { status: 404 };
  });
  return calls;
}

test("ziyaretçi kulübü, etkinlikleri ve web sitesini görür; katılmak için girişe yönlendirilir", async () => {
  mockClubBackend();
  renderAt("/clubs/4", null);
  expect(await screen.findByRole("heading", { name: "Yazılım Kulübü" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Visit website/ })).toHaveAttribute(
    "href",
    "https://yazilim.example.edu/",
  );
  expect(screen.getByRole("link", { name: /Visit website/ })).toHaveAttribute("target", "_blank");
  expect(screen.getByRole("link", { name: "Log in to join" })).toBeInTheDocument();
  expect(await screen.findByText("Git Atölyesi")).toBeInTheDocument();
  expect(screen.getByText("2026-12-12 · 13:30")).toBeInTheDocument();
  // Ziyaretçiye çekirdek ekip formu gösterilmez
  expect(screen.queryByRole("heading", { name: "Core team applications" })).not.toBeInTheDocument();
});

test("öğrenci kulübe katılır ve ayrılır", async () => {
  mockClubBackend();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderAt("/clubs/4", STUDENT);
  await userEvent.click(await screen.findByRole("button", { name: "Join club" }));
  expect(await screen.findByText("You joined the club.")).toBeInTheDocument();
  expect(screen.getByText("Member")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Leave club" }));
  expect(await screen.findByText("You left the club.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Join club" })).toBeInTheDocument();
});

test("çekirdek ekip başvurusu gönderilir, başvurulan birim listeden çıkar", async () => {
  const calls = mockClubBackend({ member: true });
  renderAt("/clubs/4", STUDENT);
  const section = (await screen.findByRole("heading", { name: "Core team applications" })).closest(
    "section",
  )!;
  await userEvent.selectOptions(within(section).getByRole("combobox"), "Design");
  await userEvent.click(within(section).getByRole("button", { name: "Apply" }));
  expect(await screen.findByText("Your application was sent.")).toBeInTheDocument();
  expect(calls.find((c) => c.path.endsWith("/core-team/apply"))?.body).toEqual({
    department: "Design",
  });
  expect(within(section).getByText("Pending")).toBeInTheDocument();
  // Başvurulan birim listeden çıkar, başvurulmamış ilk birim seçili gelir
  expect(within(section).queryByRole("option", { name: "Design" })).not.toBeInTheDocument();
  expect(within(section).getByRole("combobox")).toHaveValue("Event");
  expect(within(section).getByRole("button", { name: "Apply" })).toBeEnabled();
});

test("güvensiz web sitesi bağlantısı ve kapalı çekirdek ekip alımı gösterilmez", async () => {
  mockClubBackend({
    club: { website_url: "javascript:alert(1)", is_core_team_recruiting: false },
  });
  renderAt("/clubs/4", STUDENT);
  await screen.findByRole("heading", { name: "Yazılım Kulübü" });
  expect(screen.queryByRole("link", { name: /Visit website/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Core team applications" })).not.toBeInTheDocument();
});

test("olmayan kulüp için anlaşılır mesaj gösterilir", async () => {
  mockClubBackend();
  renderAt("/clubs/99", null);
  expect(await screen.findByText("This club could not be found.")).toBeInTheDocument();
});

test("üye sayısı ve herkese açık toplantı özetleri gösterilir (FR-35)", async () => {
  mockClubBackend();
  renderAt("/clubs/4", null);
  expect(await screen.findByText("12 members")).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: "Meeting notes" })).toBeInTheDocument();
  expect(screen.getByText("2026-11-10 · Dönem planı")).toBeInTheDocument();
});
