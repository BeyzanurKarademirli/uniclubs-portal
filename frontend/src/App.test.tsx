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
  renderAt("/announcements");
  expect(screen.getByRole("heading", { name: "Announcements" })).toBeInTheDocument();
});

test("giriş yapmamış kullanıcı korumalı sayfadan /login'e yönlendirilir", () => {
  renderAt("/dashboard");
  expect(screen.getByRole("heading", { name: "Log in" })).toBeInTheDocument();
});

test("öğrenci kendi paneline girebilir", async () => {
  renderAt("/dashboard", student);
  expect(await screen.findByRole("heading", { name: /^Hi, / })).toBeInTheDocument();
});

test("üst menüdeki ad Türkçe büyük harf kuralıyla yazılır (lang=tr)", () => {
  renderAt("/", { ...student, full_name: "Öğrenci Bir" });
  expect(screen.getByRole("link", { name: "Öğrenci" })).toHaveAttribute("lang", "tr");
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

test("giriş yapmış kullanıcı /login'den panele yönlendirilir", async () => {
  renderAt("/login", student);
  expect(await screen.findByRole("heading", { name: /^Hi, / })).toBeInTheDocument();
});



test("bilinmeyen adres 404 gösterir", () => {
  renderAt("/yok-boyle-bir-sayfa");
  expect(screen.getByRole("heading", { name: "Page not found" })).toBeInTheDocument();
});
