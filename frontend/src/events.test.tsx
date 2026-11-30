import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const STUDENT: User = { id: 7, email: "s@x.edu", role: "student", full_name: "Öğrenci" };

function ev(id: number, title: string, status = "upcoming", extra: Record<string, unknown> = {}) {
  return {
    id,
    club_id: 4,
    title,
    description: "Bring your laptop.",
    location: "Lab 2",
    event_date: "2026-12-12",
    event_time: "13:30:00",
    duration_minutes: 90,
    status,
    is_approved: true,
    max_participants: 20,
    image: null,
    gallery_url: null,
    average_rating: null,
    rating_count: 0,
    ...extra,
  };
}

const CLUB = { id: 4, name: "Yazılım Kulübü", category: "Tech", description: "", logo: null, is_active: true, is_approved: true, is_recruiting: false, is_core_team_recruiting: false, website_url: null };
const page = <T,>(items: T[]) => ({ items, total: items.length, page: 1, size: 20 });

function renderAt(path: string, user: User | null = null) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

test("etkinlik listesi: yaklaşanlar varsayılan, 'Happening now' sekmesi durumu değiştirir", async () => {
  const calls = mockApi(({ path, query }) => {
    if (path === "/api/v1/events")
      return {
        body: page(
          query.get("status") === "ongoing" ? [ev(2, "Canlı Yayın", "ongoing")] : [ev(1, "Git Atölyesi")],
        ),
      };
    return { status: 404 };
  });
  renderAt("/events");
  const card = (await screen.findByRole("heading", { name: "Git Atölyesi" })).closest("article")!;
  expect(within(card).getByRole("link")).toHaveAttribute("href", "/events/1");
  expect(within(card).getByText("13:30 · Lab 2")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("tab", { name: "Happening now" }));
  expect(await screen.findByRole("heading", { name: "Canlı Yayın" })).toBeInTheDocument();
  const statuses = calls.filter((c) => c.path === "/api/v1/events").map((c) => c.query.get("status"));
  expect(statuses).toEqual(["upcoming", "ongoing"]);
});

test("arşiv geçmiş etkinlikleri puanlarıyla listeler", async () => {
  mockApi(({ path }) =>
    path === "/api/v1/events/archive"
      ? { body: page([ev(3, "FastAPI Atölyesi", "past", { average_rating: 4.666, rating_count: 3 })]) }
      : { status: 404 },
  );
  renderAt("/events/archive");
  const card = (await screen.findByRole("heading", { name: "FastAPI Atölyesi" })).closest("article")!;
  expect(within(card).getByText("Ended")).toBeInTheDocument();
  expect(within(card).getByRole("img", { name: "Rated 4.7 out of 5 by 3 people" })).toBeInTheDocument();
});

/** Detay sayfası için kayıt durumu tutan sahte backend. */
function mockDetail(event = ev(1, "Git Atölyesi"), initial: "none" | "registered" | "waiting" = "none") {
  let state = initial;
  return mockApi(({ method, path }) => {
    if (path === "/api/v1/events/1") return { body: event };
    if (path === "/api/v1/clubs/4") return { body: CLUB };
    if (path === "/api/v1/students/me/registrations")
      return {
        body: page(state === "registered" ? [{ event_id: 1, title: event.title, event_date: "", event_time: "", event_status: "upcoming", status: "registered", attended: false }] : []),
      };
    if (path === "/api/v1/events/1/waitlist/me") return { body: { position: state === "waiting" ? 2 : null } };
    if (method === "POST" && path === "/api/v1/events/1/registrations") {
      state = "registered";
      return { status: 201, body: { event_id: 1, status: "registered", attended: false, position: null } };
    }
    if (method === "DELETE" && path === "/api/v1/events/1/registrations/me") {
      state = "none";
      return { status: 204 };
    }
    if (method === "DELETE" && path === "/api/v1/events/1/waitlist/me") {
      state = "none";
      return { status: 204 };
    }
    return { status: 404 };
  });
}

test("detay: ziyaretçi bilgileri ve kulübü görür, kayıt için girişe yönlendirilir", async () => {
  mockDetail();
  renderAt("/events/1");
  expect(await screen.findByRole("heading", { name: "Git Atölyesi" })).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Yazılım Kulübü" })).toHaveAttribute("href", "/clubs/4");
  expect(screen.getByText("13:30 · 90 min")).toBeInTheDocument();
  expect(screen.getByText("Bring your laptop.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Log in to register" })).toBeInTheDocument();
});

test("detay: öğrenci kayıt olur ve kaydını iptal eder", async () => {
  mockDetail();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderAt("/events/1", STUDENT);
  await userEvent.click(await screen.findByRole("button", { name: "Register" }));
  expect(await screen.findByText("You're registered for this event.")).toBeInTheDocument();
  await userEvent.click(await screen.findByRole("button", { name: "Cancel registration" }));
  expect(await screen.findByText("Your registration was cancelled.")).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Register" })).toBeInTheDocument();
});

test("detay: bekleme listesindeki öğrenci sırasını görür ve listeden çıkar", async () => {
  mockDetail(undefined, "waiting");
  renderAt("/events/1", STUDENT);
  expect(await screen.findByText("Waitlist #2")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Leave waitlist" }));
  expect(await screen.findByText("You left the waitlist.")).toBeInTheDocument();
});

test("detay: geçmiş etkinlikte kayıt düğmesi yok, galeri bağlantısı yeni sekmede", async () => {
  mockDetail(ev(1, "Eski Etkinlik", "past", { gallery_url: "https://drive.google.com/x" }));
  renderAt("/events/1", STUDENT);
  await screen.findByRole("heading", { name: "Eski Etkinlik" });
  expect(screen.getByText("Ended")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Register" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Photo gallery/ })).toHaveAttribute("target", "_blank");
});
