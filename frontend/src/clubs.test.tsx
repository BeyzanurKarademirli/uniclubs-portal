import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import { mockApi } from "./test/mockApi";

function club(id: number, name: string, category: string, is_recruiting = false) {
  return {
    id,
    name,
    category,
    is_recruiting,
    description: `${name} description`,
    logo: null,
    is_active: true,
    is_approved: true,
    is_core_team_recruiting: false,
    website_url: null,
  };
}

const ALL = [
  club(1, "Yapay Zeka Topluluğu", "Tech", true),
  club(2, "Müzik Kulübü", "Art"),
  club(3, "Siber Güvenlik", "Tech"),
];

/** Backend filtresini taklit eder; kulüp isteklerinin sorgularını döndürür. */
function mockClubs(items = ALL) {
  const calls = mockApi(({ path, query }) => {
    if (path === "/api/v1/users/me") return { status: 401, body: { code: "unauthenticated" } };
    if (path === "/api/v1/clubs/categories")
      return { body: [...new Set(items.map((c) => c.category))].sort() };
    if (path !== "/api/v1/clubs") return { status: 404 };
    let r = items;
    if (query.get("category")) r = r.filter((c) => c.category === query.get("category"));
    if (query.get("is_recruiting") === "true") r = r.filter((c) => c.is_recruiting);
    const q = query.get("q")?.toLocaleLowerCase("tr");
    if (q) r = r.filter((c) => c.name.toLocaleLowerCase("tr").includes(q));
    return { body: { items: r, total: r.length, page: 1, size: Number(query.get("size")) } };
  });
  return () => calls.filter((c) => c.path === "/api/v1/clubs").map((c) => c.query);
}

function renderClubs(path = "/clubs") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={null} />
    </MemoryRouter>,
  );
}

test("kulüpler kart olarak listelenir ve detaya bağlanır", async () => {
  mockClubs();
  renderClubs();
  expect(await screen.findByText("3 clubs")).toBeInTheDocument();
  const card = screen.getByRole("heading", { name: "Yapay Zeka Topluluğu" }).closest("article")!;
  expect(within(card).getByText("Recruiting")).toBeInTheDocument();
  expect(within(card).getByRole("link")).toHaveAttribute("href", "/clubs/1");
});

test("kategori ve üye alımı filtreleri birlikte çalışır (FR-05)", async () => {
  const queries = mockClubs();
  renderClubs();
  await screen.findByText("3 clubs");
  // Kategori seçenekleri mevcut kulüplerden gelir
  await waitFor(() => expect(screen.getByRole("option", { name: "Tech" })).toBeInTheDocument());
  await userEvent.selectOptions(screen.getByRole("combobox"), "Tech");
  expect(await screen.findByText("2 clubs")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("checkbox", { name: "Recruiting members" }));
  expect(await screen.findByText("1 club")).toBeInTheDocument();
  const all = queries();
  const last = all[all.length - 1];
  expect(last.get("category")).toBe("Tech");
  expect(last.get("is_recruiting")).toBe("true");
});

test("ada göre arama yapılır", async () => {
  mockClubs();
  renderClubs();
  await screen.findByText("3 clubs");
  await userEvent.type(screen.getByRole("searchbox"), "müzik");
  expect(await screen.findByText("1 club")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Müzik Kulübü" })).toBeInTheDocument();
});

test("sonuç yoksa bilgi mesajı ve filtreleri temizle düğmesi gösterilir", async () => {
  mockClubs();
  renderClubs("/clubs?category=Sports");
  expect(await screen.findByText("No clubs match your filters.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
  expect(await screen.findByText("3 clubs")).toBeInTheDocument();
});

test("filtreler adresten okunur (paylaşılan bağlantı)", async () => {
  mockClubs();
  renderClubs("/clubs?recruiting=1");
  expect(await screen.findByText("1 club")).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: "Recruiting members" })).toBeChecked();
});
