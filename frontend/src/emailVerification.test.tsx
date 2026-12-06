import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

/** D-023: e-posta doğrulaması (kayıt → "e-postanı kontrol et", /verify-email, yeniden gönder). */
const GUEST = { status: 401, body: { code: "unauthenticated", message: "x" } };
const ACCEPTED = { status: "verification_sent", message: "Kayıt isteğiniz alındı." };

function renderAt(path: string, user?: User | null) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

afterEach(() => {
  document.cookie = "csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

async function fillRegister() {
  await userEvent.type(await screen.findByLabelText("Full name"), "Ayşe Yılmaz");
  await userEvent.type(screen.getByLabelText("Email"), "ayse@firat.edu.tr");
  await userEvent.type(screen.getByLabelText("Password"), "Passw0rd!x");
  await userEvent.click(screen.getByRole("button", { name: "Sign up" }));
}

test("doğrulama açıkken kayıt 202: 'e-postanı kontrol et' ekranı, giriş denenmez", async () => {
  const calls = mockApi(({ method, path }) =>
    method === "POST" && path === "/api/v1/auth/register" ? { status: 202, body: ACCEPTED } : GUEST,
  );
  renderAt("/register", null);
  await fillRegister();
  expect(await screen.findByRole("heading", { name: "Check your email" })).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("ayse@firat.edu.tr");
  expect(calls.some((c) => c.path === "/api/v1/auth/login")).toBe(false);
  expect(screen.getByRole("link", { name: "Resend verification email" })).toHaveAttribute(
    "href",
    "/verify-email",
  );
});

test("doğrulama kapalıyken kayıt 201: eskisi gibi giriş yapılır", async () => {
  let loggedIn = false;
  const calls = mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me")
      return loggedIn
        ? { body: { id: 3, email: "ayse@firat.edu.tr", role: "student", full_name: "Ayşe" } }
        : GUEST;
    if (method === "POST" && path === "/api/v1/auth/register")
      return { status: 201, body: { id: 3, email: "ayse@firat.edu.tr", role: "student" } };
    if (method === "POST" && path === "/api/v1/auth/login") {
      loggedIn = true;
      return { body: { id: 3, email: "ayse@firat.edu.tr", role: "student" } };
    }
    return { status: 404, body: { code: "not_found", message: "x" } };
  });
  renderAt("/register", null);
  await fillRegister();
  expect(await screen.findByRole("button", { name: "Log out" })).toBeInTheDocument();
  expect(calls.some((c) => c.path === "/api/v1/auth/login")).toBe(true);
  expect(screen.queryByRole("heading", { name: "Check your email" })).not.toBeInTheDocument();
});

test("girişte email_not_verified: mesaj + yeniden gönder (adres taşınır, yanıt sabit)", async () => {
  const calls = mockApi(({ method, path }) => {
    if (method === "POST" && path === "/api/v1/auth/login")
      return { status: 403, body: { code: "email_not_verified", message: "doğrulanmadı" } };
    if (method === "POST" && path === "/api/v1/auth/verify-email/resend")
      return { status: 202, body: { status: "ok" } };
    return GUEST;
  });
  renderAt("/login", null);
  await userEvent.type(await screen.findByLabelText("Email"), "ayse@firat.edu.tr");
  await userEvent.type(screen.getByLabelText("Password"), "Passw0rd!x");
  await userEvent.click(screen.getByRole("button", { name: "Log in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("isn't verified yet");
  await userEvent.click(screen.getByRole("link", { name: "Resend verification email" }));
  expect(await screen.findByRole("heading", { name: "Verify email" })).toBeInTheDocument();
  expect(screen.getByLabelText("Email")).toHaveValue("ayse@firat.edu.tr");
  await userEvent.click(screen.getByRole("button", { name: "Send verification link" }));
  expect(await screen.findByRole("status")).toHaveTextContent("If this email belongs");
  expect(calls.find((c) => c.path.endsWith("/resend"))?.body).toEqual({
    email: "ayse@firat.edu.tr",
  });
});

test("yanlış parolada (401) yeniden gönder bağlantısı gösterilmez", async () => {
  mockApi(({ path }) =>
    path === "/api/v1/auth/login"
      ? { status: 401, body: { code: "invalid_credentials", message: "x" } }
      : GUEST,
  );
  renderAt("/login", null);
  await userEvent.type(await screen.findByLabelText("Email"), "a@b.edu");
  await userEvent.type(screen.getByLabelText("Password"), "x");
  await userEvent.click(screen.getByRole("button", { name: "Log in" }));
  await screen.findByRole("alert");
  expect(screen.queryByRole("link", { name: "Resend verification email" })).toBeNull();
});

test("e-postadaki bağlantı: jeton yalnız düğmeyle gönderilir, başarıda girişe yönlendirilir", async () => {
  const calls = mockApi(({ method, path }) =>
    method === "POST" && path === "/api/v1/auth/verify-email/confirm"
      ? { body: { status: "ok" } }
      : GUEST,
  );
  renderAt("/verify-email?token=test-dogrulama-jetonu", null);
  const button = await screen.findByRole("button", { name: "Verify my email" });
  expect(calls.some((c) => c.path.endsWith("/confirm"))).toBe(false); // açılışta tüketilmez
  await userEvent.click(button);
  expect(await screen.findByRole("status")).toHaveTextContent("Your email address is verified");
  expect(calls.find((c) => c.path.endsWith("/confirm"))?.body).toEqual({
    token: "test-dogrulama-jetonu",
  });
});

test("geçersiz/kullanılmış bağlantı: anlaşılır hata ve yeni bağlantı formu", async () => {
  mockApi(({ path }) =>
    path === "/api/v1/auth/verify-email/confirm"
      ? { status: 400, body: { code: "invalid_verification_token", message: "x" } }
      : GUEST,
  );
  renderAt("/verify-email?token=test-dogrulama-jetonu", null);
  await userEvent.click(await screen.findByRole("button", { name: "Verify my email" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("invalid, already used or expired");
  expect(screen.getByRole("button", { name: "Send verification link" })).toBeInTheDocument();
});

test("profilde e-posta değişimi onay bekler: bilgi mesajı ve bekleyen adres", async () => {
  const ME = {
    id: 7, email: "s@x.edu", role: "student", full_name: "Ayşe", student_id: "1",
    department: "SE", faculty: "", grade: 2, pending_email: null as string | null,
  }; // prettier-ignore
  const calls = mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me" && method === "PATCH")
      return { body: { ...ME, pending_email: "yeni@x.edu" } };
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/students/me/badges") return { body: { items: [], total: 0, page: 1, size: 50 } };
    return { status: 404, body: { code: "not_found", message: "x" } };
  });
  renderAt("/profile", { id: 7, email: "s@x.edu", role: "student", full_name: "Ayşe" });
  const email = await screen.findByLabelText("Email");
  await userEvent.clear(email);
  await userEvent.type(email, "yeni@x.edu");
  await userEvent.type(
    screen.getByLabelText("Current password (required to change your email)"),
    "Passw0rd!x",
  );
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  const form = screen.getByRole("button", { name: "Save changes" }).closest("form")!;
  expect(await within(form).findByText(/We sent a confirmation link to yeni@x.edu/)).toBeInTheDocument();
  expect(within(form).getByText(/Waiting for confirmation: yeni@x.edu/)).toBeInTheDocument();
  expect(screen.getByLabelText("Email")).toHaveValue("s@x.edu"); // adres henüz değişmedi
  expect(calls.find((c) => c.method === "PATCH")?.body).toMatchObject({
    email: "yeni@x.edu",
    current_password: "Passw0rd!x",
  });
});

test("bekleyen değişim iptal edilebilir; adres değişmeden kaydetmek e-posta göndermez", async () => {
  const ME = {
    id: 7, email: "s@x.edu", role: "student", full_name: "Ayşe", student_id: "1",
    department: "SE", faculty: "", grade: 2, pending_email: "yeni@x.edu" as string | null,
  }; // prettier-ignore
  const calls = mockApi(({ method, path, body }) => {
    if (path === "/api/v1/users/me" && method === "PATCH") {
      const b = body as { email?: string };
      if (b.email === "s@x.edu") ME.pending_email = null;
      return { body: ME };
    }
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/students/me/badges") return { body: { items: [], total: 0, page: 1, size: 50 } };
    return { status: 404, body: { code: "not_found", message: "x" } };
  });
  renderAt("/profile", { id: 7, email: "s@x.edu", role: "student", full_name: "Ayşe" });
  await userEvent.click(await screen.findByRole("button", { name: "Save changes" }));
  await screen.findByText("Your profile was updated.");
  expect(calls.find((c) => c.method === "PATCH")?.body).not.toHaveProperty("email");
  await userEvent.click(screen.getByRole("button", { name: "Cancel email change" }));
  expect(await screen.findByText("The pending email change was cancelled.")).toBeInTheDocument();
  expect(calls.filter((c) => c.method === "PATCH").at(-1)?.body).toEqual({ email: "s@x.edu" });
  expect(screen.queryByText(/Waiting for confirmation/)).toBeNull();
});
