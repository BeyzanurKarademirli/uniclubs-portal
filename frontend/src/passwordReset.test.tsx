import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import { mockApi } from "./test/mockApi";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

const GUEST = { status: 401, body: { code: "unauthenticated" } };

test("giriş sayfasında 'Forgot your password?' bağlantısı sıfırlama isteğine götürür", async () => {
  mockApi(() => GUEST);
  renderAt("/login");
  await userEvent.click(await screen.findByRole("link", { name: "Forgot your password?" }));
  expect(await screen.findByRole("heading", { name: "Forgot password" })).toBeInTheDocument();
});

test("e-posta girilince sıfırlama isteği gider ve hesap sızdırmayan mesaj gösterilir", async () => {
  const calls = mockApi(({ method, path }) =>
    method === "POST" && path === "/api/v1/auth/password-reset/request"
      ? { status: 202, body: { status: "ok" } }
      : GUEST,
  );
  renderAt("/forgot-password");
  await userEvent.type(await screen.findByLabelText("Email"), " ogrenci1@demo.edu ");
  await userEvent.click(screen.getByRole("button", { name: "Send reset link" }));
  expect(await screen.findByRole("status")).toHaveTextContent("If an account uses this email");
  expect(calls.find((c) => c.path.endsWith("/request"))?.body).toEqual({
    email: "ogrenci1@demo.edu",
  });
});

test("429 rate_limit_exceeded anlaşılır bir hata olarak gösterilir", async () => {
  mockApi(({ path }) =>
    path === "/api/v1/auth/password-reset/request"
      ? { status: 429, body: { code: "rate_limit_exceeded", message: "Çok fazla istek" } }
      : GUEST,
  );
  renderAt("/forgot-password");
  await userEvent.type(await screen.findByLabelText("Email"), "a@b.edu");
  await userEvent.click(screen.getByRole("button", { name: "Send reset link" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Too many requests. Please wait");
});

test("e-postadaki bağlantı: jetonla yeni parola belirlenir", async () => {
  const calls = mockApi(({ method, path }) =>
    method === "POST" && path === "/api/v1/auth/password-reset/confirm"
      ? { body: { status: "ok" } }
      : GUEST,
  );
  renderAt("/reset-password?token=abc123");
  await userEvent.type(await screen.findByLabelText("New password"), "Yeni1234!");
  await userEvent.type(screen.getByLabelText("New password (again)"), "Yeni1234!");
  await userEvent.click(screen.getByRole("button", { name: "Set new password" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Your password was changed");
  expect(calls.find((c) => c.path.endsWith("/confirm"))?.body).toEqual({
    token: "abc123",
    new_password: "Yeni1234!",
  });
  const links = screen.getAllByRole("link", { name: "Log in" }); // üst menüde de var
  expect(links.length).toBeGreaterThan(0);
  links.forEach((a) => expect(a).toHaveAttribute("href", "/login"));
});

test("parolalar eşleşmezse istek gönderilmez", async () => {
  const calls = mockApi(() => GUEST);
  renderAt("/reset-password?token=abc123");
  await userEvent.type(await screen.findByLabelText("New password"), "Yeni1234!");
  await userEvent.type(screen.getByLabelText("New password (again)"), "Baska1234!");
  await userEvent.click(screen.getByRole("button", { name: "Set new password" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The two passwords don't match.");
  expect(calls.some((c) => c.path.endsWith("/confirm"))).toBe(false);
});

test("geçersiz/süresi dolmuş jeton çevrilmiş hata ve yeni bağlantı isteme bağlantısı gösterir", async () => {
  mockApi(({ path }) =>
    path === "/api/v1/auth/password-reset/confirm"
      ? { status: 400, body: { code: "invalid_reset_token", message: "geçersiz" } }
      : GUEST,
  );
  renderAt("/reset-password?token=bad");
  await userEvent.type(await screen.findByLabelText("New password"), "Yeni1234!");
  await userEvent.type(screen.getByLabelText("New password (again)"), "Yeni1234!");
  await userEvent.click(screen.getByRole("button", { name: "Set new password" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("invalid or has expired");
  expect(screen.getByRole("link", { name: "Request a new reset link" })).toHaveAttribute(
    "href",
    "/forgot-password",
  );
});

test("jetonsuz /reset-password eksik bağlantı uyarısı gösterir", async () => {
  mockApi(() => GUEST);
  renderAt("/reset-password");
  expect(await screen.findByRole("alert")).toHaveTextContent("incomplete");
  expect(screen.queryByLabelText("New password")).not.toBeInTheDocument();
});

test("oturum açıkken de sıfırlama sayfası açılır (ziyaretçiye özel değil)", async () => {
  mockApi(({ path }) =>
    path === "/api/v1/users/me"
      ? { body: { id: 7, email: "a@b.edu", role: "student", full_name: "A" } }
      : GUEST,
  );
  renderAt("/reset-password?token=abc");
  expect(await screen.findByLabelText("New password")).toBeInTheDocument();
});
