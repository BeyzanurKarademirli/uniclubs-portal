import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";

function renderAt(path: string, user: User | null = null) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

const student: User = { id: 1, email: "a@x.edu", full_name: "Ayşe", role: "student" };
const manager: User = { id: 2, email: "b@x.edu", full_name: "Ali", role: "club_manager" };
const admin: User = { id: 3, email: "c@x.edu", full_name: "Admin", role: "admin" };

test("ana sayfa herkese açık", () => {
  renderAt("/");
  expect(screen.getByRole("heading", { name: "Welcome to UniClubs" })).toBeInTheDocument();
});

test("genel rotalar ziyaretçiye açık", () => {
  renderAt("/events/5");
  expect(screen.getByRole("heading", { name: "Event" })).toBeInTheDocument();
});

test("giriş yapmamış kullanıcı korumalı sayfadan /login'e yönlendirilir", () => {
  renderAt("/dashboard");
  expect(screen.getByRole("heading", { name: "Log in" })).toBeInTheDocument();
});

test("öğrenci kendi paneline girebilir", () => {
  renderAt("/dashboard", student);
  expect(screen.getByRole("heading", { name: "My Dashboard" })).toBeInTheDocument();
});

test("öğrenci kulüp paneline giremez (403)", () => {
  renderAt("/club-admin", student);
  expect(screen.getByRole("heading", { name: "Access denied" })).toBeInTheDocument();
});

test("kulüp yöneticisi kulüp paneline girer, sistem paneline giremez", () => {
  const { unmount } = renderAt("/club-admin/members", manager);
  expect(screen.getByRole("heading", { name: "Members" })).toBeInTheDocument();
  unmount();
  renderAt("/system-admin", manager);
  expect(screen.getByRole("heading", { name: "Access denied" })).toBeInTheDocument();
});

test("sistem yöneticisi sistem paneline girebilir", () => {
  renderAt("/system-admin/audit", admin);
  expect(screen.getByRole("heading", { name: "Audit Log" })).toBeInTheDocument();
});

test("giriş yapmış kullanıcı /login'den panele yönlendirilir", () => {
  renderAt("/login", student);
  expect(screen.getByRole("heading", { name: "My Dashboard" })).toBeInTheDocument();
});

test("/events/archive, /events/:id ile karışmaz", () => {
  renderAt("/events/archive");
  expect(screen.getByRole("heading", { name: "Event Archive" })).toBeInTheDocument();
});

test("bilinmeyen adres 404 gösterir", () => {
  renderAt("/yok-boyle-bir-sayfa");
  expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
});
