import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const OWNER: User = { id: 1, email: "o@x.edu", role: "student", full_name: "Sahip" };
const OTHER: User = { id: 2, email: "b@x.edu", role: "student", full_name: "Başka" };
const page = <T,>(items: T[]) => ({ items, total: items.length, page: 1, size: 20 });

function team(over: Record<string, unknown> = {}) {
  return {
    id: 5, title: "İHA Takımı", competition: "TEKNOFEST", description: "Otonom iniş",
    needed_roles: ["Gömülü yazılım", "Mekanik"], needed_count: 3, accepted_count: 1, status: "open",
    owner_name: "Sahip", created_at: "2026-11-29T22:30:00", contact_email: null, members: null,
    is_owner: false, my_request_status: null, ...over,
  };
}

function renderAt(path: string, user: User | null) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

test("liste: kartlar, filtreler backend'e iletilir, varsayılan yalnızca açık ilanlar", async () => {
  const calls = mockApi(({ path }) => (path === "/api/v1/teams" ? { body: page([team()]) } : { status: 404 }));
  renderAt("/teams", null);
  const card = (await screen.findByRole("heading", { name: "İHA Takımı" })).closest("article")!;
  expect(within(card).getByText("Gömülü yazılım")).toBeInTheDocument();
  expect(within(card).getByText("1 / 3 joined · Sahip")).toBeInTheDocument();
  expect(within(card).getByRole("link")).toHaveAttribute("href", "/teams/5");

  await userEvent.selectOptions(screen.getByRole("combobox"), "TÜBİTAK");
  await userEvent.click(screen.getByRole("checkbox", { name: "Include closed" }));
  await userEvent.type(screen.getByRole("searchbox"), "mekanik");
  await waitFor(() => expect(calls.filter((c) => c.path === "/api/v1/teams").at(-1)?.query.get("role")).toBe("mekanik"));
  const q = calls.filter((c) => c.path === "/api/v1/teams").at(-1)!.query;
  expect(q.get("competition")).toBe("TÜBİTAK");
  expect(q.get("status")).toBeNull();
  expect(calls.filter((c) => c.path === "/api/v1/teams")[0].query.get("status")).toBe("open");
});

test("ilan oluşturma: roller eklenir/çıkarılır, gönderilince detaya gidilir", async () => {
  const calls = mockApi(({ method, path }) => {
    if (method === "POST" && path === "/api/v1/teams") return { status: 201, body: team({ id: 9, title: "Roket" }) };
    if (path === "/api/v1/teams/9") return { body: team({ id: 9, title: "Roket", is_owner: true }) };
    if (path === "/api/v1/teams/9/requests") return { body: page([]) };
    return { status: 404 };
  });
  renderAt("/teams/new", OWNER);
  await userEvent.type(await screen.findByLabelText("Project title"), "Roket");
  await userEvent.selectOptions(screen.getByLabelText("Competition"), "TÜBİTAK");
  const role = screen.getByLabelText("Looking for");
  await userEvent.type(role, "Aviyonik{Enter}");
  await userEvent.type(role, "Yazılım{Enter}");
  await userEvent.click(screen.getByRole("button", { name: "Remove Aviyonik" }));
  const count = screen.getByLabelText("How many teammates do you need?");
  await userEvent.clear(count);
  await userEvent.type(count, "4");
  // Sınır dışı değer kutudan çıkınca düzeltilir
  await userEvent.clear(count);
  await userEvent.type(count, "50");
  await userEvent.tab();
  expect(count).toHaveValue(20);
  await userEvent.clear(count);
  await userEvent.type(count, "4");
  await userEvent.click(screen.getByRole("button", { name: "Publish listing" }));
  expect(await screen.findByRole("heading", { name: "Roket" })).toBeInTheDocument();
  expect(calls.find((c) => c.method === "POST")?.body).toEqual({
    title: "Roket", competition: "TÜBİTAK", description: "", needed_roles: ["Yazılım"], needed_count: 4,
  });
});

test("detay (başka öğrenci): katılma isteği gönderir; iletişim bilgisi görünmez", async () => {
  const calls = mockApi(({ method, path }) => {
    if (path === "/api/v1/teams/5") return { body: team() };
    if (path === "/api/v1/teams/5/requests") return { status: 403, body: { code: "forbidden", message: "x" } };
    if (method === "POST" && path === "/api/v1/teams/5/join")
      return { status: 201, body: { status: "pending" } };
    return { status: 404 };
  });
  renderAt("/teams/5", OTHER);
  expect(await screen.findByRole("heading", { name: "İHA Takımı" })).toBeInTheDocument();
  expect(screen.queryByText("Contact")).not.toBeInTheDocument();
  await userEvent.type(screen.getByLabelText(/Message to the team/), "Gömülüde deneyimim var");
  await userEvent.click(screen.getByRole("button", { name: "Send request" }));
  expect(await screen.findByText("Your request was sent. The team owner will review it.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Send request" })).not.toBeInTheDocument();
  expect(calls.find((c) => c.method === "POST")?.body).toEqual({ message: "Gömülüde deneyimim var" });
});

test("detay (ilan sahibi): istekleri onaylar/reddeder, iletişim ve üyeleri görür, ilanı kaldırır", async () => {
  const requests = [
    { id: 1, team_id: 5, student_id: 21, student_name: "Ayşe", message: "Mekanikte iyiyim", status: "pending", applied_at: "" },
    { id: 2, team_id: 5, student_id: 22, student_name: "Ali", message: "", status: "pending", applied_at: "" },
  ];
  const members = ["Sahip"];
  const calls = mockApi(({ method, path }) => {
    if (path === "/api/v1/teams/5" && method === "GET")
      return {
        body: team({ contact_email: "o@x.edu", members, accepted_count: members.length - 1, is_owner: true }),
      };
    if (path === "/api/v1/teams/5/requests") return { body: page(requests) };
    const m = path.match(/^\/api\/v1\/teams\/requests\/(\d+)\/(approve|reject)$/);
    if (m) {
      const r = requests.find((x) => x.id === Number(m[1]))!;
      r.status = m[2] === "approve" ? "approved" : "rejected";
      if (r.status === "approved") members.push(r.student_name);
      return { body: { status: r.status } };
    }
    if (method === "DELETE" && path === "/api/v1/teams/5") return { status: 204 };
    if (path === "/api/v1/teams") return { body: page([]) };
    return { status: 404 };
  });
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderAt("/teams/5", OWNER);
  expect(await screen.findByRole("link", { name: "o@x.edu" })).toHaveAttribute("href", "mailto:o@x.edu");
  const ayse = (await screen.findByText("Ayşe")).closest("li")!;
  expect(within(ayse).getByText("Mekanikte iyiyim")).toBeInTheDocument();
  await userEvent.click(within(ayse).getByRole("button", { name: "Accept" }));
  expect(await screen.findByText("Ayşe joined the team.")).toBeInTheDocument();
  const ali = screen.getByText("Ali").closest("li")!;
  await userEvent.click(within(ali).getByRole("button", { name: "Decline" }));
  expect(await screen.findByText("Ali's request was declined.")).toBeInTheDocument();
  expect(screen.getByText("No pending requests.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Join requests (0)" })).toBeInTheDocument();
  // Kendi ilanına katılma formu yok
  expect(screen.queryByRole("button", { name: "Send request" })).not.toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "Remove listing" }));
  expect(await screen.findByRole("heading", { name: "Project Teams" })).toBeInTheDocument();
  expect(calls.some((c) => c.method === "DELETE")).toBe(true);
});

test("ziyaretçi ilan oluşturmak isteyince girişe yönlendirilir", async () => {
  mockApi(({ path }) => (path === "/api/v1/teams" ? { body: page([]) } : { status: 401, body: { code: "unauthenticated" } }));
  renderAt("/teams", null);
  await userEvent.click((await screen.findAllByRole("link", { name: "Post a team" }))[0]);
  expect(await screen.findByRole("heading", { name: "Log in" })).toBeInTheDocument();
});

test("detay: bekleyen isteği olan öğrenci formu değil isteğin durumunu görür", async () => {
  mockApi(({ path }) =>
    path === "/api/v1/teams/5" ? { body: team({ my_request_status: "pending" }) } : { status: 404 },
  );
  renderAt("/teams/5", OTHER);
  expect(await screen.findByText("Your request is waiting for the owner's decision.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Send request" })).not.toBeInTheDocument();
});
