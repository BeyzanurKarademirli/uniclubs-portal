import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const ME: User = { id: 7, email: "ayse@x.edu", role: "student", full_name: "Ayşe" };
const page = <T,>(items: T[]) => ({ items, total: items.length, page: 1, size: 100 });

function renderAt(path: string, user: User | null = ME) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

test("panel: yaklaşan ve geçmiş etkinlikler, sertifikalar, kulüpler ve başvurular", async () => {
  mockApi(({ path }) => {
    if (path === "/api/v1/students/me/registrations")
      return {
        body: page([
          { event_id: 2, title: "Git Atölyesi", event_date: "2026-12-12", event_time: "13:30:00", event_status: "upcoming", status: "registered", attended: false },
          { event_id: 1, title: "FastAPI Atölyesi", event_date: "2026-11-22", event_time: "14:00:00", event_status: "past", status: "registered", attended: true },
          { event_id: 3, title: "Docker Atölyesi", event_date: "2026-12-14", event_time: "10:00:00", event_status: "upcoming", status: "waiting", attended: false, position: 2 },
        ]),
      };
    if (path === "/api/v1/certificates/me")
      return { body: page([{ code: "ABC123", event_title: "FastAPI Atölyesi", event_date: "2026-11-22", download_url: "/api/v1/certificates/ABC123/pdf" }]) };
    if (path === "/api/v1/students/me/clubs")
      return { body: page([{ id: 4, name: "Yazılım Kulübü", category: "Tech", description: "", logo: null, is_active: true, is_approved: true, is_recruiting: false, is_core_team_recruiting: false, website_url: null }]) };
    if (path === "/api/v1/students/me/core-team-applications")
      return { body: page([{ id: 1, club_id: 4, club_name: "Yazılım Kulübü", department: "Design", status: "approved", applied_at: "" }]) };
    return { status: 404 };
  });
  renderAt("/dashboard");
  expect(await screen.findByRole("heading", { name: "Hi, Ayşe" })).toBeInTheDocument();

  const upcoming = screen.getByRole("heading", { name: "My upcoming events" }).closest("section")!;
  expect(within(upcoming).getByRole("link", { name: /Git Atölyesi/ })).toHaveAttribute("href", "/events/2");

  expect(within(upcoming).queryByText(/Docker/)).not.toBeInTheDocument();
  const waiting = screen.getByRole("heading", { name: "My waitlist spots" }).closest("section")!;
  expect(within(waiting).getByRole("link", { name: /Docker Atölyesi/ })).toHaveAttribute("href", "/events/3");
  expect(within(waiting).getByText("Waitlist #2")).toBeInTheDocument();

  const past = screen.getByRole("heading", { name: "Past events" }).closest("section")!;
  expect(within(past).getByText("Attended · you can rate it")).toBeInTheDocument();

  const certs = screen.getByRole("heading", { name: "My certificates" }).closest("section")!;
  expect(within(certs).getByRole("link", { name: "Download PDF" })).toHaveAttribute("href", "/api/v1/certificates/ABC123/pdf");
  expect(within(certs).getByRole("link", { name: "Verification page" })).toHaveAttribute("href", "/certificates/verify/ABC123");

  const clubs = screen.getByRole("heading", { name: "My clubs" }).closest("section")!;
  expect(within(clubs).getByRole("link", { name: "Yazılım Kulübü" })).toHaveAttribute("href", "/clubs/4");
  expect(screen.getByText("Accepted")).toBeInTheDocument();
});

test("panel: boş hesapta yönlendirici boş durumlar gösterilir", async () => {
  mockApi(({ path }) => (path.startsWith("/api/v1/") && path.includes("/me") ? { body: page([]) } : { status: 404 }));
  renderAt("/dashboard");
  expect(await screen.findByText("You're not registered for any upcoming events.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Browse events" })).toHaveAttribute("href", "/events");
  expect(screen.getByText("Certificates appear here after you attend an event.")).toBeInTheDocument();
});

test("profil: bilgiler yüklenir, kaydedilir; çakışan e-posta anlaşılır hata verir", async () => {
  let email = "ayse@x.edu";
  const calls = mockApi(({ method, path, body }) => {
    if (path === "/api/v1/users/me" && method === "GET")
      return { body: { id: 7, email, role: "student", full_name: "Ayşe", student_id: "123", department: "SE", faculty: "Tech", grade: 2 } };
    if (path === "/api/v1/users/me" && method === "PATCH") {
      const b = body as { email: string };
      if (b.email === "taken@x.edu") return { status: 409, body: { code: "duplicate_email", message: "x" } };
      email = b.email;
      return { body: { id: 7, email, role: "student", full_name: "Ayşe", student_id: "123", department: "SE", faculty: "Tech", grade: 2 } };
    }
    return { status: 404 };
  });
  renderAt("/profile");
  const emailInput = await screen.findByLabelText("Email");
  expect(emailInput).toHaveValue("ayse@x.edu");
  expect(screen.getByLabelText("Year")).toHaveValue("2");

  await userEvent.clear(emailInput);
  await userEvent.type(emailInput, "taken@x.edu");
  await userEvent.type(screen.getByLabelText(/Current password \(required/), "Passw0rd!x");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("This email is already registered.");

  await userEvent.clear(emailInput);
  await userEvent.type(emailInput, "new@x.edu");
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText("Your profile was updated.")).toBeInTheDocument();
  expect(calls.filter((c) => c.method === "PATCH").at(-1)?.body).toMatchObject({
    email: "new@x.edu",
    grade: 2,
    student_id: "123",
    current_password: "Passw0rd!x",
  });
  // kaydedilen e-posta yeni referans: mevcut parola alanı gizlenir (parola bellekte kalmaz)
  expect(screen.queryByLabelText(/Current password \(required/)).not.toBeInTheDocument();
});

const PROFILE_ME = { id: 7, email: "a@x.edu", role: "student", full_name: "Ayşe", student_id: null, department: "", faculty: "", grade: null };

test("profil: parola değiştirilir, alanlar temizlenir, oturum yenilenir ve bilgi mesajı görünür", async () => {
  const calls = mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me" && method === "GET") return { body: PROFILE_ME };
    if (path === "/api/v1/users/me/password" && method === "POST") return { status: 204 };
    return { status: 404 };
  });
  renderAt("/profile");
  await userEvent.type(await screen.findByLabelText("Current password"), "Eski1234!");
  await userEvent.type(screen.getByLabelText("New password"), "Yeni1234!");
  await userEvent.type(screen.getByLabelText("New password (again)"), "Yeni1234!");
  await userEvent.click(screen.getByRole("button", { name: "Change password" }));
  expect(await screen.findByText(/Your password was changed/)).toBeInTheDocument();
  expect(calls.find((c) => c.path === "/api/v1/users/me/password")?.body).toEqual({
    current_password: "Eski1234!",
    new_password: "Yeni1234!",
  });
  expect(screen.getByLabelText("Current password")).toHaveValue("");
  expect(screen.getByLabelText("New password")).toHaveValue("");
  // oturum yenilendi: kullanıcı bilgisi yeniden okundu ve sayfa açık kaldı
  expect(calls.filter((c) => c.path === "/api/v1/users/me" && c.method === "GET").length).toBeGreaterThan(1);
  expect(screen.getByRole("heading", { name: "Profile" })).toBeInTheDocument();
});

test("profil: parola tekrarı uyuşmazsa istek gitmez; yanlış mevcut parola anlaşılır hata verir", async () => {
  const calls = mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me" && method === "GET") return { body: PROFILE_ME };
    if (path === "/api/v1/users/me/password" && method === "POST")
      return { status: 403, body: { code: "invalid_current_password", message: "x" } };
    return { status: 404 };
  });
  renderAt("/profile");
  await userEvent.type(await screen.findByLabelText("Current password"), "Yanlis123!");
  await userEvent.type(screen.getByLabelText("New password"), "Yeni1234!");
  await userEvent.type(screen.getByLabelText("New password (again)"), "Baska1234!");
  await userEvent.click(screen.getByRole("button", { name: "Change password" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The two passwords don't match.");
  expect(calls.some((c) => c.path === "/api/v1/users/me/password")).toBe(false);

  const again = screen.getByLabelText("New password (again)");
  await userEvent.clear(again);
  await userEvent.type(again, "Yeni1234!");
  await userEvent.click(screen.getByRole("button", { name: "Change password" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The current password is incorrect.");
});

test("profil: parola değişince oturum yenilenemezse giriş sayfasına yönlendirilir", async () => {
  let changed = false;
  mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me" && method === "GET")
      return changed ? { status: 401, body: { code: "unauthenticated" } } : { body: PROFILE_ME };
    if (path === "/api/v1/users/me/password" && method === "POST") {
      changed = true;
      return { status: 204 };
    }
    return { status: 404 };
  });
  renderAt("/profile");
  await userEvent.type(await screen.findByLabelText("Current password"), "Eski1234!");
  await userEvent.type(screen.getByLabelText("New password"), "Yeni1234!");
  await userEvent.type(screen.getByLabelText("New password (again)"), "Yeni1234!");
  await userEvent.click(screen.getByRole("button", { name: "Change password" }));
  expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();
});

test("profil: hesap silinince oturum kapanır ve ana sayfaya dönülür", async () => {
  mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me" && method === "GET")
      return { body: { id: 7, email: "a@x.edu", role: "student", full_name: "Ayşe", student_id: null, department: "", faculty: "", grade: null } };
    if (path === "/api/v1/users/me" && method === "DELETE") return { status: 204 };
    return { status: 404 };
  });
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderAt("/profile");
  await userEvent.click(await screen.findByRole("button", { name: "Delete my account" }));
  expect(await screen.findByRole("heading", { name: "Welcome to UniClubs" })).toBeInTheDocument();
  expect(screen.getAllByRole("link", { name: "Log in" }).length).toBeGreaterThan(0);
});

test("sertifika doğrulama: geçerli kod sonuç kartı, geçersiz kod uyarı gösterir; kod girişiyle arama", async () => {
  mockApi(({ path }) => {
    if (path === "/api/v1/certificates/verify/ABC123")
      return { body: { valid: true, full_name: "Ayşe Yılmaz", event_title: "FastAPI Atölyesi", event_date: "2026-11-22" } };
    if (path.startsWith("/api/v1/certificates/verify/")) return { status: 404, body: { code: "not_found", message: "x" } };
    return { status: 401, body: { code: "unauthenticated" } };
  });
  renderAt("/certificates/verify", null);
  await userEvent.type(await screen.findByLabelText("Certificate code"), "WRONG");
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
  expect(await screen.findByText("✗ Certificate not found")).toBeInTheDocument();

  const input = screen.getByLabelText("Certificate code");
  await userEvent.clear(input);
  await userEvent.type(input, "ABC123");
  await userEvent.click(screen.getByRole("button", { name: "Verify" }));
  expect(await screen.findByText("✓ Valid certificate")).toBeInTheDocument();
  expect(screen.getByText("Ayşe Yılmaz")).toBeInTheDocument();
});
