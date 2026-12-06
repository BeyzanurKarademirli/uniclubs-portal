import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";
import Stars from "./components/Stars";

const STUDENT: User = { id: 7, email: "s@x.edu", role: "student", full_name: "Öğrenci" };

const PAST = {
  id: 1,
  club_id: 4,
  title: "FastAPI Atölyesi",
  description: "",
  location: "Derslik A1",
  event_date: "2026-11-22",
  event_time: "14:00:00",
  duration_minutes: 120,
  status: "past",
  is_approved: true,
  max_participants: 30,
  image: null,
  gallery_url: null,
  average_rating: 4.5,
  rating_count: 2,
  club_name: "Yazılım Kulübü",
  registered_count: 2,
  my_status: null as string | null,
  my_position: null,
  my_attended: null as boolean | null,
};

type Rating = { score: number; comment: string; rated_on: string };

/** Puanları tutan sahte backend. attended: öğrencinin yoklaması işaretli mi. */
function mockRatings(opts: { attended?: boolean; registered?: boolean } = {}) {
  const ratings: Rating[] = [
    { score: 5, comment: "Harikaydı", rated_on: "2026-11-23" },
    { score: 4, comment: "", rated_on: "2026-11-23" },
  ];
  let mine: Rating | null = null;
  const all = () => (mine ? [mine, ...ratings] : ratings);
  const calls = mockApi(({ method, path, body }) => {
    // Öğrencinin kaydı ve yoklaması etkinlik yanıtında gelir
    if (path === "/api/v1/events/1")
      return {
        body: {
          ...PAST,
          my_status: opts.registered === false ? null : "registered",
          my_attended: opts.registered === false ? null : (opts.attended ?? true),
        },
      };
    if (path === "/api/v1/events/1/ratings/me") return { body: mine };
    if (path === "/api/v1/events/1/ratings" && method === "GET") {
      const items = all();
      const avg = items.reduce((a, r) => a + r.score, 0) / items.length;
      return { body: { average: Math.round(avg * 10) / 10, count: items.length, items, total: items.length, page: 1, size: 10 } };
    }
    if (path === "/api/v1/events/1/ratings" && method === "POST") {
      const b = body as { score: number; comment: string };
      mine = { ...b, rated_on: "2026-11-30" };
      return { body: mine };
    }
    return { status: 404 };
  });
  return calls;
}

function renderAt(user: User | null) {
  return render(
    <MemoryRouter initialEntries={["/events/1"]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

test("yıldız gösterimi: dolu / yarım / boş ve bir ondalık basamak (FR-24)", () => {
  const { container } = render(<Stars average={3.7} count={12} />);
  expect(screen.getByRole("img", { name: "Rated 3.7 out of 5 by 12 people" })).toBeInTheDocument();
  expect(container.querySelectorAll(".star--full")).toHaveLength(3);
  expect(container.querySelectorAll(".star--half")).toHaveLength(1);
});

test("ziyaretçi ortalamayı ve yorumları görür, yorum sahibi gösterilmez, form yok", async () => {
  mockRatings();
  renderAt(null);
  const section = (await screen.findByRole("heading", { name: "Ratings" })).closest("section")!;
  expect(await within(section).findByRole("img", { name: "Rated 4.5 out of 5 by 2 people" })).toBeInTheDocument();
  expect(within(section).getByText("Harikaydı")).toBeInTheDocument();
  // Adsız yorumda zaman yalnız gün düzeyinde (D-022): saat yok, gün kaymaz
  const dates = within(section).getAllByText("11/23/2026");
  expect(dates[0]).toHaveAttribute("datetime", "2026-11-23");
  expect(within(section).queryByRole("button", { name: "Submit rating" })).not.toBeInTheDocument();
});

test("yoklaması işaretli katılımcı puan ve yorum verir, tekrar gönderince güncellenir (FR-23)", async () => {
  const calls = mockRatings({ attended: true });
  const eventCalls = () => calls.filter((c) => c.path === "/api/v1/events/1").length;
  renderAt(STUDENT);
  const section = (await screen.findByRole("heading", { name: "Ratings" })).closest("section")!;
  // Puan seçmeden gönderilemez
  await userEvent.click(await within(section).findByRole("button", { name: "Submit rating" }));
  expect(await within(section).findByText("Please choose 1 to 5 stars.")).toBeInTheDocument();

  await userEvent.click(within(section).getByRole("radio", { name: "4 stars" }));
  await userEvent.type(within(section).getByRole("textbox"), "Çok faydalı");
  await userEvent.click(within(section).getByRole("button", { name: "Submit rating" }));
  expect(await within(section).findByText("Thanks for your rating!")).toBeInTheDocument();
  // Başlıktaki ortalama da yenilenir
  expect(eventCalls()).toBeGreaterThan(1);
  expect(calls.find((c) => c.method === "POST")?.body).toEqual({ score: 4, comment: "Çok faydalı" });
  const list = await within(section).findByRole("list");
  expect(within(list).getByText("Çok faydalı")).toBeInTheDocument();

  await userEvent.click(within(section).getByRole("radio", { name: "5 stars" }));
  await userEvent.click(within(section).getByRole("button", { name: "Update rating" }));
  expect(await within(section).findByText("Your rating was updated.")).toBeInTheDocument();
});

test("kayıtlı ama yoklaması işaretsiz öğrenciye form yerine açıklama gösterilir", async () => {
  mockRatings({ attended: false });
  renderAt(STUDENT);
  expect(
    await screen.findByText("Only participants whose attendance was recorded can rate this event."),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Submit rating" })).not.toBeInTheDocument();
});
