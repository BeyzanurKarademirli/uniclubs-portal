import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const MANAGER: User = { id: 2, email: "m@x.edu", role: "club_manager", full_name: "Yönetici" };
const EVENT = {
  id: 5, club_id: 1, title: "Git Atölyesi", description: "", location: "Lab 2",
  event_date: "2026-11-30", event_time: "10:00:00", duration_minutes: 90, status: "ongoing",
  is_approved: true, max_participants: 20, image: null, gallery_url: null, average_rating: null, rating_count: 0,
};

/** Yoklama durumunu tutan sahte backend. */
function mockAttendance(initiallyOpen: boolean) {
  let open = initiallyOpen;
  let tokenNo = 0;
  const people = [
    { student_id: 11, full_name: "Ayşe", department: "SE", attended: false },
    { student_id: 12, full_name: "Ali", department: "CE", attended: true },
  ];
  const calls = mockApi(({ method, path, body, query }) => {
    if (path === "/api/v1/events/5") return { body: EVENT };
    if (path === "/api/v1/events/5/attendance/token")
      return open
        ? { body: { token: `tok-${++tokenNo}`, expires_in: 120, refresh_every: 60 } }
        : { status: 409, body: { code: "attendance_closed", message: "x" } };
    if (path === "/api/v1/events/5/registrations") {
      const q = query.get("q")?.toLowerCase();
      const items = q ? people.filter((p) => p.full_name.toLowerCase().includes(q)) : people;
      return {
        body: {
          items,
          total: items.length,
          page: 1,
          size: 50,
          registered_count: people.length,
          attended_count: people.filter((p) => p.attended).length,
        },
      };
    }
    if (method === "POST" && path === "/api/v1/events/5/attendance/open") {
      open = true;
      return { body: { open_until: "2026-11-30T12:30:00" } };
    }
    if (method === "POST" && path === "/api/v1/events/5/attendance/close") {
      open = false;
      return { body: { certificates_issued: people.filter((p) => p.attended).length } };
    }
    const m = path.match(/^\/api\/v1\/events\/5\/attendance\/(\d+)$/);
    if (method === "PATCH" && m) {
      const p = people.find((x) => x.student_id === Number(m[1]))!;
      p.attended = (body as { attended: boolean }).attended;
      return { body: { attended: p.attended, attended_at: p.attended ? "2026-11-30T11:00:00" : null } };
    }
    return { status: 404 };
  });
  return calls;
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/club-admin/events/5/attendance"]}>
      <App initialUser={MANAGER} />
    </MemoryRouter>,
  );
}

test("yoklama açıkken QR ve canlı sayaç gösterilir; QR check-in adresini taşır", async () => {
  mockAttendance(true);
  renderPage();
  const qr = await screen.findByRole("img", { name: "Attendance QR code" });
  expect(qr.getAttribute("src")).toMatch(/^data:image\/png;base64,/);
  expect(screen.getByRole("status", { name: "" })).toBeDefined();
  expect(await screen.findByText("1")).toBeInTheDocument(); // 1 / 2 present
  expect(screen.getByText("/ 2")).toBeInTheDocument();
});

test("yoklama kapalıyken açılır, sonra kapatılınca sertifika sayısı bildirilir", async () => {
  mockAttendance(false);
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderPage();
  await userEvent.click(await screen.findByRole("button", { name: "Open attendance" }));
  expect(await screen.findByRole("img", { name: "Attendance QR code" })).toBeInTheDocument();
  expect(screen.getByText("Attendance is open. Show the QR code to participants.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Close attendance" }));
  expect(await screen.findByText("Attendance closed. 1 certificate issued.")).toBeInTheDocument();
  expect(screen.queryByRole("img", { name: "Attendance QR code" })).not.toBeInTheDocument();
});

test("elle işaretleme backend'e gider ve sayaç güncellenir", async () => {
  const calls = mockAttendance(true);
  renderPage();
  const row = (await screen.findByText("Ayşe")).closest("li")!;
  await userEvent.click(within(row).getByRole("checkbox", { name: "Present" }));
  await waitFor(() => expect(within(row).getByRole("checkbox")).toBeChecked());
  expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ attended: true });
  expect(screen.getByText("2")).toBeInTheDocument();
});

test("öğrenci yoklama ekranına giremez (403)", async () => {
  mockAttendance(true);
  render(
    <MemoryRouter initialEntries={["/club-admin/events/5/attendance"]}>
      <App initialUser={{ id: 9, email: "s@x.edu", role: "student", full_name: "S" }} />
    </MemoryRouter>,
  );
  expect(await screen.findByRole("heading", { name: "Access denied" })).toBeInTheDocument();
});

test("elle işaretleme backend hata verirse geri alınır ve hata gösterilir", async () => {
  mockApi(({ method, path }) => {
    if (path === "/api/v1/events/5") return { body: EVENT };
    if (path === "/api/v1/events/5/attendance/token")
      return { body: { token: "t", expires_in: 120, refresh_every: 60 } };
    if (path === "/api/v1/events/5/registrations")
      return { body: { items: [{ student_id: 11, full_name: "Ayşe", department: "SE", attended: false }], total: 1, page: 1, size: 100 } };
    if (method === "PATCH") return { status: 403, body: { code: "forbidden", message: "x" } };
    return { status: 404 };
  });
  renderPage();
  const row = (await screen.findByText("Ayşe")).closest("li")!;
  await userEvent.click(within(row).getByRole("checkbox", { name: "Present" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("You don't have permission to do this.");
  expect(within(row).getByRole("checkbox")).not.toBeChecked();
});

test("katılımcı listesi aranır; sayaç aramadan etkilenmez", async () => {
  mockAttendance(true);
  renderPage();
  await screen.findByText("Ayşe");
  await userEvent.type(screen.getByRole("searchbox"), "ali");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  await waitFor(() => expect(screen.queryByText("Ayşe")).not.toBeInTheDocument());
  expect(screen.getByText("Ali")).toBeInTheDocument();
  expect(screen.getByText("/ 2")).toBeInTheDocument();
});
