import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi, type MockRequest } from "./test/mockApi";

const STUDENT: User = { id: 5, email: "s@x.edu", role: "student", full_name: "Ayşe Yılmaz" };
const MANAGER: User = { id: 2, email: "y@x.edu", role: "club_manager", full_name: "Yönetici", managed_club_id: 1 };
const CLUB = { id: 1, name: "Yazılım Kulübü", category: "Tech", description: "", logo: null, is_active: true, is_approved: true,
  is_recruiting: false, is_core_team_recruiting: false, website_url: null };
const msg = (id: number, extra: Record<string, unknown> = {}) => ({
  id, receiver_club_id: 1, parent_id: null, sender_name: "Ayşe Yılmaz", content: `Mesaj ${id}`,
  sent_at: "2026-12-03T10:00:00", is_read: false, is_hidden: false, ...extra,
});
const page = (items: unknown[], extra: Record<string, unknown> = {}) => ({ items, total: items.length, page: 1, size: 20, unread: 0, thread: null, ...extra });

function setup() {
  const sent = [msg(10, { is_read: true })];
  const replies = [msg(11, { parent_id: 10, sender_name: "Yazılım Kulübü Yöneticisi", content: "Merhaba!" }),
    msg(12, { parent_id: 10, sender_name: "Yazılım Kulübü Yöneticisi", is_hidden: true, content: "" })];
  let reported = false;
  const calls = mockApi(({ method, path, query, body }) => {
    if (path === "/api/v1/clubs" && method === "GET") return { body: { items: [CLUB], total: 1, page: 1, size: 100 } };
    if (path === "/api/v1/clubs/1") return { body: CLUB };
    if (path === "/api/v1/messages") {
      const scope = query.get("scope"); const t = query.get("thread_id");
      if (scope === "sent" && !t) return { body: page(sent) };
      if (scope === "sent" && t === "10") return { body: page(replies, { thread: sent[0] }) };
      if (scope === "inbox" && !t) return { body: page([msg(20), msg(21, { is_read: true })], { unread: 1 }) };
      if (scope === "inbox" && t === "20") return { body: page([], { thread: msg(20) }) };
    }
    if (path === "/api/v1/clubs/1/messages" && method === "POST") {
      const m = msg(13, { content: (body as { content: string }).content });
      sent.unshift(m);
      return { status: 201, body: m };
    }
    if (path === "/api/v1/messages/11/report") {
      if (reported) return { status: 409, body: { code: "duplicate_request", message: "x" } };
      reported = true;
      return { status: 201, body: { id: 1, message_id: 11, status: "open", reason: "", created_at: "2026-12-03T10:00:00", resolved_at: null } };
    }
    if (path === "/api/v1/messages/20/read") return { body: msg(20, { is_read: true }) };
    if (path === "/api/v1/messages/20/reply") return { status: 201, body: msg(30, { parent_id: 20 }) };
    return { status: 404, body: { code: "not_found", message: "x" } };
  });
  return calls;
}
const find = (calls: MockRequest[], method: string, path: string) => calls.filter((c) => c.method === method && c.path === path);

function renderAt(path: string, user: User) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}

test("öğrenci: kulüp detaydan gelen kulüp seçili, mesaj gönderir; karakter sayacı", async () => {
  const calls = setup();
  renderAt("/messages?club=1", STUDENT);
  const mine = await screen.findByRole("heading", { name: "My conversations" });
  expect(within(mine.closest("section")!).getByText("Seen by the club", { exact: false })).toBeInTheDocument();
  expect(await screen.findByLabelText("Club")).toHaveValue("1");
  await userEvent.type(screen.getByLabelText("Your message"), "Etkinliğe nasıl katılırım?");
  expect(screen.getByText("26 / 1000")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(await screen.findByText("Your message was sent to Yazılım Kulübü.")).toBeInTheDocument();
  expect(find(calls, "POST", "/api/v1/clubs/1/messages")[0].body).toEqual({ content: "Etkinliğe nasıl katılırım?" });
  expect(screen.getByLabelText("Your message")).toHaveValue("");
  expect(await screen.findByText("Etkinliğe nasıl katılırım?")).toBeInTheDocument();
});

test("öğrenci: konuşma, gizlenen mesaj ve kulübün yanıtını şikâyet (tekrarı engellenir)", async () => {
  setup();
  renderAt("/messages?t=10", STUDENT);
  expect(await screen.findByRole("heading", { name: "Conversation with Yazılım Kulübü" })).toBeInTheDocument();
  expect(screen.getByText("Merhaba!")).toBeInTheDocument();
  expect(screen.getByText("This message was hidden.")).toBeInTheDocument();
  // Kendi mesajında ve gizli mesajda şikâyet yok: tek düğme
  const buttons = screen.getAllByRole("button", { name: "Report" });
  expect(buttons).toHaveLength(1);
  await userEvent.click(buttons[0]);
  await userEvent.type(screen.getByLabelText(/Why are you reporting/), "Hakaret");
  await userEvent.click(screen.getByRole("button", { name: "Send report" }));
  expect(await screen.findByText(/system admin will review/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Report" })).not.toBeInTheDocument();
});

test("yönetici: gelen kutusu okunmamış sayısı, konuşmayı açınca okundu, yanıt gönderir", async () => {
  const calls = setup();
  renderAt("/club-admin/messages", MANAGER);
  expect(await screen.findByText("1 unread")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("link", { name: /Mesaj 20/ }));
  expect(await screen.findByRole("heading", { name: "Message from Ayşe Yılmaz" })).toBeInTheDocument();
  expect(find(calls, "PATCH", "/api/v1/messages/20/read")).toHaveLength(1);
  expect(screen.getByRole("button", { name: "Report" })).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Your reply"), "Hoş geldin");
  await userEvent.click(screen.getByRole("button", { name: "Send reply" }));
  expect(await screen.findByText(/Your reply was sent/)).toBeInTheDocument();
  expect(find(calls, "POST", "/api/v1/messages/20/reply")[0].body).toEqual({ content: "Hoş geldin" });
});

test("gönderim hatasında taslak korunur", async () => {
  mockApi(({ path, method }) => {
    if (path === "/api/v1/clubs" && method === "GET") return { body: { items: [CLUB], total: 1, page: 1, size: 100 } };
    if (path === "/api/v1/messages") return { body: page([]) };
    if (path === "/api/v1/clubs/1/messages") return { status: 429, body: { code: "rate_limit_exceeded", message: "x" } };
    return { status: 404, body: { code: "not_found", message: "x" } };
  });
  renderAt("/messages?club=1", STUDENT);
  await userEvent.type(await screen.findByLabelText("Your message"), "Taslak");
  await userEvent.click(screen.getByRole("button", { name: "Send message" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Too many requests");
  expect(screen.getByLabelText("Your message")).toHaveValue("Taslak");
});
