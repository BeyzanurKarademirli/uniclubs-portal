import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const STUDENT: User = { id: 7, email: "s@x.edu", role: "student", full_name: "Ayşe" };
const ME = { id: 7, email: "s@x.edu", role: "student", full_name: "Ayşe", student_id: "1", department: "SE", faculty: "", grade: 2 };

function renderAt(path: string, user: User | null = STUDENT) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

test("profilde kazanılan rozetler simgesi, açıklaması ve tarihiyle", async () => {
  mockApi(({ path }) => {
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/students/me/badges")
      return { body: { items: [
        { code: "first_step", name: "İlk Adım", description: "İlk etkinliğe katılım", icon: "", awarded_at: "2026-11-26T12:00:00" },
        { code: "critic", name: "Eleştirmen", description: "İlk puan", icon: "", awarded_at: "2026-11-27T12:00:00" },
      ], total: 2, page: 1, size: 50 } };
    return { status: 404 };
  });
  renderAt("/profile");
  const panel = (await screen.findByRole("heading", { name: "My badges" })).closest("section")!;
  expect(await within(panel).findByText("İlk Adım")).toBeInTheDocument();
  expect(within(panel).getByText("İlk etkinliğe katılım")).toBeInTheDocument();
  expect(within(panel).getByText("👣")).toBeInTheDocument();
  expect(within(panel).getAllByRole("listitem")).toHaveLength(2);
});

test("rozet yoksa bilgi metni; öğrenci profili olmayan hesapta bölüm hiç yok", async () => {
  mockApi(({ path }) => {
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/students/me/badges") return { body: { items: [], total: 0, page: 1, size: 50 } };
    return { status: 404 };
  });
  const { unmount } = renderAt("/profile");
  expect(await screen.findByText(/No badges yet/)).toBeInTheDocument();
  unmount();
  mockApi(({ path }) => {
    if (path === "/api/v1/users/me") return { body: ME };
    if (path === "/api/v1/students/me/badges") return { status: 403, body: { code: "no_student_profile", message: "x" } };
    return { status: 404 };
  });
  renderAt("/profile");
  await screen.findByLabelText("Email");
  await new Promise((r) => setTimeout(r, 50));
  expect(screen.queryByRole("heading", { name: "My badges" })).not.toBeInTheDocument();
});

test("kayıt ekranında aydınlatma metni bağlantısı; metin sayfası Türkçe", async () => {
  mockApi(() => ({ status: 401, body: { code: "unauthenticated", message: "x" } }));
  const { unmount } = renderAt("/register", null);
  const link = await screen.findByRole("link", { name: /privacy notice \(KVKK Aydınlatma Metni\)/ });
  expect(link).toHaveAttribute("href", "/privacy");
  expect(link).toHaveAttribute("target", "_blank");
  unmount();
  renderAt("/privacy", null);
  const article = (await screen.findByRole("heading", { name: /Aydınlatma Metni/ })).closest("article")!;
  expect(article).toHaveAttribute("lang", "tr");
  expect(within(article).getByText(/Groq Inc\. \(ABD\)/)).toBeInTheDocument();
  // D-022: hesap silinince mesaj içeriği de silinir
  expect(within(article).getByText(/gönderdiğiniz mesajların içeriği silinir/)).toBeInTheDocument();
  expect(screen.getAllByRole("link", { name: "Privacy notice (KVKK)" }).length).toBeGreaterThan(0);
});
