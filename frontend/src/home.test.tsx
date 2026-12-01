import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const ME: User = { id: 7, email: "a@x.edu", role: "student", full_name: "Ayşe" };
const page = <T,>(items: T[]) => ({ items, total: items.length, page: 1, size: 20 });
const CLUB = { id: 1, name: "Yazılım Kulübü", category: "Tech", description: "", logo: null, is_active: true, is_approved: true, is_recruiting: false, is_core_team_recruiting: false, website_url: null };
const EVENT = { id: 2, club_id: 1, title: "Git Atölyesi", description: "", location: "Lab 2", event_date: "2026-12-12", event_time: "13:30:00", duration_minutes: 60, status: "upcoming", is_approved: true, max_participants: 20, image: null, gallery_url: null, average_rating: null, rating_count: 0 };
const STATS = {
  counts: { clubs: 12, upcoming_events: 5, students: 340 },
  top_rated_events: [{ id: 1, title: "FastAPI Atölyesi", club_id: 1, average_rating: 4.7, rating_count: 3 }],
  popular_events: [{ id: 2, title: "Git Atölyesi", club_id: 1, registrations: 18 }],
  top_rated_clubs: [{ id: 1, name: "Yazılım Kulübü", average_rating: 4.6, rating_count: 5 }],
  popular_clubs: [{ id: 1, name: "Yazılım Kulübü", members: 4 }],
  slides: [{ id: 9, title: "Hoş geldiniz!", type: "general", image: null, club_id: null, published_at: "2026-11-29T22:30:00" }],
};

function mockHome() {
  return mockApi(({ path }) => {
    if (path === "/api/v1/stats/home") return { body: STATS };
    if (path === "/api/v1/events") return { body: page([EVENT]) };
    if (path === "/api/v1/students/me/clubs") return { body: page([CLUB]) };
    return { status: 404 };
  });
}

function renderAt(path: string, user: User | null = null) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

test("ana sayfa: istatistik kartları, duyuru slaytı, yaklaşan etkinlikler, öne çıkanlar", async () => {
  mockHome();
  renderAt("/");
  const stats = await screen.findByRole("region", { name: "Campus at a glance" });
  expect(within(stats).getByRole("link", { name: "12 Active clubs" })).toHaveAttribute("href", "/clubs");
  expect(within(stats).getByText("340")).toBeInTheDocument();

  const slide = screen.getByRole("link", { name: /Hoş geldiniz!/ });
  expect(slide).toHaveAttribute("href", "/announcements#announcement-9");
  // UTC 22:30 Türkiye'de ertesi gün
  expect(within(slide).getByText("11/30/2026")).toBeInTheDocument();

  expect(await screen.findByRole("heading", { name: "Git Atölyesi" })).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Rated 4.7 out of 5 by 3 people" })).toBeInTheDocument();
  expect(screen.getByText("4 members")).toBeInTheDocument();
  // FR-29: dört sıralama da görünür
  const popular = screen.getByRole("heading", { name: "Most popular events" }).closest("div")!;
  expect(within(popular).getByText("18 registrations")).toBeInTheDocument();
  const ratedClubs = screen.getByRole("heading", { name: "Top rated clubs" }).closest("div")!;
  expect(within(ratedClubs).getByRole("img", { name: "Rated 4.6 out of 5 by 5 people" })).toBeInTheDocument();
  // Ziyaretçide "kulüplerim" yok
  expect(screen.queryByRole("heading", { name: "My clubs" })).not.toBeInTheDocument();
});

test("ana sayfa: giriş yapmış öğrenciye isimle karşılama ve kulüpleri", async () => {
  mockHome();
  renderAt("/", ME);
  expect(await screen.findByRole("heading", { name: "Welcome back, Ayşe" })).toBeInTheDocument();
  const mine = (await screen.findByRole("heading", { name: "My clubs" })).closest("section")!;
  expect(within(mine).getByRole("link", { name: "Yazılım Kulübü" })).toHaveAttribute("href", "/clubs/1");
});

test("ana sayfa: istatistik servisi hata verse de sayfa açılır", async () => {
  mockApi(({ path }) => (path === "/api/v1/events" ? { body: page([EVENT]) } : { status: 500, body: { code: "internal_error" } }));
  renderAt("/");
  expect(await screen.findByRole("heading", { name: "Git Atölyesi" })).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Campus at a glance" })).not.toBeInTheDocument();
});

test("duyurular: tür sekmesi backend'e iletilir, kulüp adı gösterilir, boş durum", async () => {
  const calls = mockApi(({ path, query }) => {
    if (path === "/api/v1/clubs") return { body: page([CLUB]) };
    if (path === "/api/v1/announcements") {
      const type = query.get("type");
      const items = [
        { id: 1, club_id: 1, title: "Yeni dönem toplantısı", content: "Salı 18:00\nHerkes davetli", announcement_type: "club", is_core_team: false, image: null, is_published: true, published_at: "2026-11-30T06:00:00" },
        { id: 2, club_id: null, title: "Akademik takvim", content: "Final haftası", announcement_type: "school", is_core_team: false, image: null, is_published: true, published_at: "2026-11-29T06:00:00" },
      ].filter((a) => !type || a.announcement_type === type);
      return { body: page(items) };
    }
    return { status: 404 };
  });
  renderAt("/announcements");
  const card = (await screen.findByRole("heading", { name: "Yeni dönem toplantısı" })).closest("article")!;
  expect(await within(card).findByRole("link", { name: "Yazılım Kulübü" })).toHaveAttribute("href", "/clubs/1");
  expect(within(card).getByText("Club")).toBeInTheDocument();
  expect(card.id).toBe("announcement-1");

  await userEvent.click(screen.getByRole("tab", { name: "School" }));
  expect(await screen.findByRole("heading", { name: "Akademik takvim" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Yeni dönem toplantısı" })).not.toBeInTheDocument();
  expect(calls.filter((c) => c.path === "/api/v1/announcements").at(-1)?.query.get("type")).toBe("school");

  await userEvent.click(screen.getByRole("tab", { name: "Core team" }));
  expect(await screen.findByText("No announcements yet.")).toBeInTheDocument();
});

test("slayttan gelinen duyuru vurgulanır", async () => {
  mockApi(({ path }) => {
    if (path === "/api/v1/clubs") return { body: page([]) };
    if (path === "/api/v1/announcements")
      return {
        body: page([
          { id: 1, club_id: null, title: "Birinci", content: "", announcement_type: "general", is_core_team: false, image: null, is_published: true, published_at: "2026-11-30T06:00:00" },
          { id: 2, club_id: null, title: "İkinci", content: "", announcement_type: "general", is_core_team: false, image: null, is_published: true, published_at: "2026-11-29T06:00:00" },
        ]),
      };
    return { status: 404 };
  });
  renderAt("/announcements#announcement-2");
  const second = (await screen.findByRole("heading", { name: "İkinci" })).closest("article")!;
  await vi.waitFor(() => expect(second).toHaveClass("ann-card--highlight"));
  expect(screen.getByRole("heading", { name: "Birinci" }).closest("article")).not.toHaveClass("ann-card--highlight");
});
