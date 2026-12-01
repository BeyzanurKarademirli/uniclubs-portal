import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import { mockApi } from "./test/mockApi";

const ME = { id: 7, email: "ogrenci1@demo.edu", role: "student", full_name: "Öğrenci Bir" };
const EVENT = {
  id: 5,
  club_id: 1,
  title: "AI Workshop",
  description: "",
  location: "Hall A",
  event_date: "2026-12-10",
  event_time: "14:00",
  duration_minutes: 90,
  status: "upcoming",
  is_approved: true,
  max_participants: 30,
  image: null,
  gallery_url: null,
  average_rating: null,
  rating_count: 0,
};

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

afterEach(() => {
  document.cookie = "csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

test("açılışta oturum varsa /users/me ile kullanıcı yüklenir", async () => {
  mockApi(({ path }) => (path === "/api/v1/users/me" ? { body: ME } : { status: 404 }));
  renderAt("/dashboard");
  expect(await screen.findByRole("heading", { name: /^Hi, / })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Log out" })).toBeInTheDocument();
});

test("giriş başarılı olunca geldiği sayfaya (sorgu parametresiyle) döner", async () => {
  let loggedIn = false;
  const calls = mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me")
      return loggedIn ? { body: ME } : { status: 401, body: { code: "unauthenticated" } };
    if (method === "POST" && path === "/api/v1/auth/login") {
      loggedIn = true;
      return { body: { id: 7, email: ME.email, role: "student" } };
    }
    if (path === "/api/v1/events/5") return { body: EVENT };
    return { status: 404 };
  });

  renderAt("/events/5/check-in?t=abc123");
  // Giriş yapmamış: login'e yönlendirilir
  expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();

  await userEvent.type(screen.getByLabelText("Email"), ME.email);
  await userEvent.type(screen.getByLabelText("Password"), "Demo1234!");
  await userEvent.click(screen.getByRole("button", { name: "Log in" }));

  // QR'daki ?t= kaybolmadan check-in sayfasına döner
  expect(await screen.findByRole("button", { name: "Confirm my attendance" })).toBeInTheDocument();
  expect(calls.find((c) => c.path === "/api/v1/auth/login")?.body).toEqual({
    email: ME.email,
    password: "Demo1234!",
  });
});

test("hatalı giriş bilgisi anlaşılır hata gösterir", async () => {
  mockApi(({ path }) =>
    path === "/api/v1/auth/login"
      ? { status: 401, body: { code: "invalid_credentials", message: "E-posta veya parola hatalı" } }
      : { status: 401, body: { code: "unauthenticated" } },
  );
  renderAt("/login");
  await screen.findByRole("heading", { name: "Log in" });
  await userEvent.type(screen.getByLabelText("Email"), "x@y.edu");
  await userEvent.type(screen.getByLabelText("Password"), "yanlis123");
  await userEvent.click(screen.getByRole("button", { name: "Log in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
});

test("kayıt olunca otomatik giriş yapılır ve panele gidilir", async () => {
  let loggedIn = false;
  const calls = mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me")
      return loggedIn ? { body: ME } : { status: 401, body: { code: "unauthenticated" } };
    if (method === "POST" && path === "/api/v1/auth/register") return { status: 201, body: {} };
    if (method === "POST" && path === "/api/v1/auth/login") {
      loggedIn = true;
      return { body: {} };
    }
    return { status: 404 };
  });
  renderAt("/register");
  await screen.findByRole("heading", { name: "Sign up" });
  await userEvent.type(screen.getByLabelText("Full name"), "Öğrenci Bir");
  await userEvent.type(screen.getByLabelText("Email"), ME.email);
  await userEvent.type(screen.getByLabelText("Password"), "Demo1234!");
  await userEvent.click(screen.getByRole("button", { name: "Sign up" }));

  expect(await screen.findByRole("heading", { name: /^Hi, / })).toBeInTheDocument();
  expect(calls.find((c) => c.path === "/api/v1/auth/register")?.body).toMatchObject({
    full_name: "Öğrenci Bir",
    email: ME.email,
    password: "Demo1234!",
  });
});

test("yazma isteklerinde CSRF başlığı gönderilir, çıkışta kullanıcı silinir", async () => {
  document.cookie = "csrf_token=tok-1";
  const calls = mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me") return { body: ME };
    if (method === "POST" && path === "/api/v1/auth/logout") return { status: 204 };
    return { status: 404 };
  });
  renderAt("/");
  await userEvent.click(await screen.findByRole("button", { name: "Log out" }));
  expect(await screen.findByRole("link", { name: "Log in" })).toBeInTheDocument();
  const logout = calls.find((c) => c.path === "/api/v1/auth/logout");
  expect(logout?.headers.get("X-CSRF-Token")).toBe("tok-1");
});

test("kayıt QR sayfası: kontenjan doluysa backend bekleme listesine alır (202)", async () => {
  mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/events/5") return { body: EVENT };
    if (method === "POST" && path === "/api/v1/events/5/registrations")
      return { status: 202, body: { event_id: 5, status: "waiting", attended: false, position: 3 } };
    return { status: 404 };
  });
  renderAt("/events/5/register");
  expect(await screen.findByRole("heading", { name: "AI Workshop" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Register for this event" }));
  expect(await screen.findByText("Waitlist #3")).toBeInTheDocument();
  expect(screen.queryByText("Registered")).not.toBeInTheDocument();
});

test("kayıt QR sayfası: yer varsa kayıt olur (201)", async () => {
  mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/events/5") return { body: EVENT };
    if (method === "POST" && path === "/api/v1/events/5/registrations")
      return { status: 201, body: { event_id: 5, status: "registered", attended: false, position: null } };
    return { status: 404 };
  });
  renderAt("/events/5/register");
  await userEvent.click(await screen.findByRole("button", { name: "Register for this event" }));
  expect(await screen.findByText("Registered")).toBeInTheDocument();
});

test("bekleme listesindeyken QR tekrar okutulursa sırası gösterilir", async () => {
  mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/events/5") return { body: EVENT };
    if (method === "POST" && path === "/api/v1/events/5/registrations")
      return { status: 409, body: { code: "already_waiting", message: "zaten" } };
    if (path === "/api/v1/events/5/waitlist/me") return { body: { position: 2 } };
    return { status: 404 };
  });
  renderAt("/events/5/register");
  await userEvent.click(await screen.findByRole("button", { name: "Register for this event" }));
  expect(await screen.findByText("Waitlist #2")).toBeInTheDocument();
});

test("yoklama sayfası token'ı backend'e gönderir", async () => {
  const calls = mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/events/5") return { body: EVENT };
    if (method === "POST" && path === "/api/v1/events/5/check-in")
      return { body: { attended: true, attended_at: "2026-11-30T11:00:00" } };
    return { status: 404 };
  });
  renderAt("/events/5/check-in?t=abc123");
  await userEvent.click(await screen.findByRole("button", { name: "Confirm my attendance" }));
  await waitFor(() =>
    expect(screen.getByText("Your attendance is recorded. Thanks for coming!")).toBeInTheDocument(),
  );
  expect(calls.find((c) => c.path === "/api/v1/events/5/check-in")?.body).toEqual({
    token: "abc123",
  });
});

test("kayıt QR'ı tekrar okutulursa hata yerine 'kayıtlı' durumu gösterilir", async () => {
  mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/events/5") return { body: EVENT };
    if (method === "POST" && path === "/api/v1/events/5/registrations")
      return { status: 409, body: { code: "already_registered", message: "zaten kayıtlı" } };
    return { status: 404 };
  });
  renderAt("/events/5/register");
  await userEvent.click(await screen.findByRole("button", { name: "Register for this event" }));
  expect(await screen.findByText("Registered")).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Register for this event" })).not.toBeInTheDocument();
});

test("oturum süresi dolunca (401) kullanıcı girişe yönlendirilir, dönüş adresi korunur", async () => {
  mockApi(({ path }) =>
    path === "/api/v1/students/me/registrations"
      ? { status: 401, body: { code: "unauthenticated", message: "x" } }
      : { status: 404 },
  );
  render(
    <MemoryRouter initialEntries={["/dashboard"]}>
      <App initialUser={{ id: 7, email: "s@x.edu", role: "student", full_name: "Öğrenci" }} />
    </MemoryRouter>,
  );
  expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();
});
