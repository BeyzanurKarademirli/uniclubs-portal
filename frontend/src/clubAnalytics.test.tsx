import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { fillMonths } from "./pages/clubAdmin/ClubAnalyticsPage";
import { mockApi, type MockRequest } from "./test/mockApi";

const MANAGER: User = { id: 2, email: "y@x.edu", role: "club_manager", full_name: "Yönetici", managed_club_id: 1 };
const CLUB = { id: 1, name: "Yazılım Kulübü", category: "Tech", description: "", logo: null, is_active: true, is_approved: true,
  is_recruiting: false, is_core_team_recruiting: false, website_url: null };
const month = (m: string, reg: number, att: number) => ({
  month: m, event_count: 1, registered_count: reg, attended_count: att, completed_registered_count: reg,
  no_show_count: reg - att, no_show_rate: reg ? (reg - att) / reg : null,
});
const ANALYTICS = {
  club_id: 1, date_from: null, date_to: null, event_count: 3, registered_count: 20, attended_count: 15,
  completed_registered_count: 20, no_show_count: 5, no_show_rate: 0.25, rating_count: 4, average_rating: 4.5,
  rating_distribution: [1, 2, 3, 4, 5].map((s) => ({ score: s, count: s === 5 ? 2 : s === 4 ? 2 : 0 })),
  monthly_trend: [month("2026-09", 8, 6), month("2026-11", 12, 9)],
  waitlist: { waiting_count: 2, promoted_count: 3, left_count: 1, promotion_rate: 0.5 },
};

function setup(analytics: unknown = ANALYTICS) {
  return mockApi(({ path }) => {
    if (path === "/api/v1/clubs/1") return { body: CLUB };
    if (path === "/api/v1/clubs/1/analytics") return { body: analytics };
    return { status: 404, body: { code: "not_found", message: "x" } };
  });
}
const lastQuery = (calls: MockRequest[]) => calls.filter((c) => c.path.endsWith("/analytics")).at(-1)!.query;

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={MANAGER} />
    </MemoryRouter>,
  );
}

test("boş aylar sıfırla doldurulur, yıl geçişi dahil", () => {
  expect(fillMonths([month("2026-11", 1, 1), month("2027-02", 2, 1)]).map((m) => m.month)).toEqual([
    "2026-11", "2026-12", "2027-01", "2027-02",
  ]);
  expect(fillMonths([])).toEqual([]);
});

test("analitik: sayılar, aylık grafik ve tablo, puan dağılımı, bekleme listesi", async () => {
  setup();
  renderAt("/club-admin/analytics");
  const kpis = await screen.findByRole("region", { name: "Club statistics" });
  expect(within(kpis).getByText("25%")).toBeInTheDocument();
  expect(within(kpis).getByText("4.5")).toBeInTheDocument();
  expect(within(kpis).getByText("Average rating (4 ratings)")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: /registrations and check-ins per month/ })).toBeInTheDocument();
  // Ekim (etkinlik yok) tabloda sıfırla görünür
  const table = screen.getByRole("table");
  expect(within(table).getAllByRole("row")).toHaveLength(4);
  expect(screen.getByText("5 stars").closest("li")).toHaveTextContent("2");
  expect(screen.getByText("Promotion rate").closest("div")).toHaveTextContent("50%");
});

test("tarih aralığı backend'e ve indirme bağlantılarına gider", async () => {
  const calls = setup();
  renderAt("/club-admin/analytics");
  await screen.findByRole("region", { name: "Club statistics" });
  await userEvent.type(screen.getByLabelText("From"), "2026-09-01");
  await userEvent.type(screen.getByLabelText("To"), "2026-11-30");
  await screen.findByRole("button", { name: "All time" });
  expect(lastQuery(calls).get("date_from")).toBe("2026-09-01");
  expect(lastQuery(calls).get("date_to")).toBe("2026-11-30");
  const xlsx = screen.getByRole("link", { name: "Download Attendance as Excel" });
  expect(xlsx).toHaveAttribute("href", "/api/v1/clubs/1/export/attendance.xlsx?date_from=2026-09-01&date_to=2026-11-30");
  expect(screen.getByRole("link", { name: "Download Members as CSV" })).toHaveAttribute(
    "href", "/api/v1/clubs/1/export/members.csv?date_from=2026-09-01&date_to=2026-11-30",
  );
});

test("etkinlik yoksa boş durum; puan yoksa ortalama tire", async () => {
  setup({ ...ANALYTICS, event_count: 0, registered_count: 0, attended_count: 0, no_show_rate: null,
    rating_count: 0, average_rating: null, monthly_trend: [] });
  renderAt("/club-admin/analytics");
  expect(await screen.findByText("No events in this period.")).toBeInTheDocument();
  expect(screen.queryByRole("img", { name: /per month/ })).not.toBeInTheDocument();
  expect(screen.getAllByText("—")).toHaveLength(2);
});
