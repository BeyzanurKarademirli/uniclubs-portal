import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi, type MockRequest } from "./test/mockApi";

const STUDENT: User = { id: 7, email: "s@x.edu", role: "student", full_name: "Ayşe" };

function renderAt(user: User | null) {
  return render(
    <MemoryRouter initialEntries={["/announcements"]}>
      <App initialUser={user} />
    </MemoryRouter>,
  );
}
const chatCalls = (calls: MockRequest[], path: string) => calls.filter((c) => c.path === path);

test("ziyaretçi: önce jeton alır, soruyu jetonla gönderir, yanıtı gösterir; Enter ile gönderim", async () => {
  const calls = mockApi(({ path, body }) => {
    if (path === "/api/v1/chat/csrf") return { body: { csrf_token: "tok-1", expires_in: 900 } };
    if (path === "/api/v1/chat") return { body: { reply: `Yanıt: ${(body as { message: string }).message}` } };
    return { status: 200, body: { items: [], total: 0, page: 1, size: 20 } };
  });
  renderAt(null);
  await userEvent.click(screen.getByRole("button", { name: "Chat assistant" }));
  expect(screen.getByRole("dialog", { name: "UniClubs assistant" })).toBeInTheDocument();
  expect(screen.getByText(/Please don't share personal information/)).toBeInTheDocument();
  const input = screen.getByLabelText("Your question");
  expect(input).toHaveFocus();
  await userEvent.type(input, "Bu hafta hangi etkinlikler var?{Enter}");
  expect(await screen.findByText("Yanıt: Bu hafta hangi etkinlikler var?")).toBeInTheDocument();
  const send = chatCalls(calls, "/api/v1/chat")[0];
  expect(send.headers.get("X-CSRF-Token")).toBe("tok-1");
  expect(send.body).toEqual({ message: "Bu hafta hangi etkinlikler var?" });
  // İkinci soruda jeton yeniden alınmaz
  await userEvent.type(input, "Teşekkürler{Enter}");
  await screen.findByText("Yanıt: Teşekkürler");
  expect(chatCalls(calls, "/api/v1/chat/csrf")).toHaveLength(1);
});

test("anahtar yoksa (503) 'kullanılamıyor', soru kutuda kalır; Esc pencereyi kapatır", async () => {
  mockApi(({ path }) => {
    if (path === "/api/v1/chat") return { status: 503, body: { code: "internal_error", message: "x" } };
    return { status: 200, body: { items: [], total: 0, page: 1, size: 20 } };
  });
  renderAt(STUDENT);
  await userEvent.click(screen.getByRole("button", { name: "Chat assistant" }));
  await userEvent.type(screen.getByLabelText("Your question"), "Merhaba");
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The chat assistant is unavailable right now");
  expect(screen.getByLabelText("Your question")).toHaveValue("Merhaba");
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Chat assistant" })).toHaveFocus();
});

test("oturumlu kullanıcı ziyaretçi jetonu almaz; süresi dolan ziyaretçi jetonu bir kez yenilenir", async () => {
  const calls = mockApi(({ path }) => (path === "/api/v1/chat" ? { body: { reply: "ok" } } : { status: 200, body: { items: [], total: 0, page: 1, size: 20 } }));
  const { unmount } = renderAt(STUDENT);
  await userEvent.click(screen.getByRole("button", { name: "Chat assistant" }));
  await userEvent.type(screen.getByLabelText("Your question"), "Soru{Enter}");
  await screen.findByText("ok");
  expect(chatCalls(calls, "/api/v1/chat/csrf")).toHaveLength(0);
  unmount();

  let chats = 0;
  const calls2 = mockApi(({ path }) => {
    if (path === "/api/v1/chat/csrf") return { body: { csrf_token: "taze", expires_in: 900 } };
    if (path === "/api/v1/chat")
      return ++chats === 1
        ? { status: 403, body: { code: "csrf_failed", message: "x" } }
        : { body: { reply: "yeniden denendi" } };
    return { status: 200, body: { items: [], total: 0, page: 1, size: 20 } };
  });
  renderAt(null);
  await userEvent.click(screen.getByRole("button", { name: "Chat assistant" }));
  await userEvent.type(screen.getByLabelText("Your question"), "Soru{Enter}");
  expect(await screen.findByText("yeniden denendi")).toBeInTheDocument();
  const tries = chatCalls(calls2, "/api/v1/chat");
  expect(tries).toHaveLength(2);
  expect(tries[1].headers.get("X-CSRF-Token")).toBe("taze");
});
