import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

/** D-025: "Log out" yalnız bu cihaz; profilde "Sign out of all devices". */
const STUDENT: User = { id: 7, email: "s@x.edu", role: "student", full_name: "Ayşe" };
const ME = { ...STUDENT, student_id: "1", department: "SE", faculty: "", grade: 2, pending_email: null };

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={STUDENT} />
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.restoreAllMocks();
  document.cookie = "csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

function backend() {
  return mockApi(({ method, path }) => {
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/students/me/badges") return { body: { items: [], total: 0, page: 1, size: 50 } };
    if (method === "POST" && path === "/api/v1/auth/logout-all") return { status: 204 };
    if (method === "POST" && path === "/api/v1/auth/logout") return { status: 204 };
    return { status: 404, body: { code: "not_found", message: "x" } };
  });
}

test("profilde tüm cihazlardan çıkış: onaydan sonra CSRF ile çağrılır ve girişe döner", async () => {
  document.cookie = "csrf_token=tok-9";
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const calls = backend();
  renderAt("/profile");
  await userEvent.click(await screen.findByRole("button", { name: "Sign out of all devices" }));
  expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();
  const call = calls.find((c) => c.path === "/api/v1/auth/logout-all");
  expect(call?.method).toBe("POST");
  expect(call?.headers.get("X-CSRF-Token")).toBe("tok-9");
  expect(calls.some((c) => c.path === "/api/v1/auth/logout")).toBe(false);
});

test("onay verilmezse istek gönderilmez", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(false);
  const calls = backend();
  renderAt("/profile");
  await userEvent.click(await screen.findByRole("button", { name: "Sign out of all devices" }));
  expect(calls.some((c) => c.path === "/api/v1/auth/logout-all")).toBe(false);
  expect(screen.getByRole("heading", { name: "Profile" })).toBeInTheDocument();
});

test("üst menüdeki 'Log out' yalnız /auth/logout çağırır (bu cihaz)", async () => {
  const calls = backend();
  renderAt("/");
  await userEvent.click(await screen.findByRole("button", { name: "Log out" }));
  expect(await screen.findByRole("link", { name: "Log in" })).toBeInTheDocument();
  expect(calls.some((c) => c.path === "/api/v1/auth/logout")).toBe(true);
  expect(calls.some((c) => c.path === "/api/v1/auth/logout-all")).toBe(false);
});
