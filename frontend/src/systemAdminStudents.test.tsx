import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import App from "./App";
import type { User } from "./auth/AuthContext";
import { mockApi } from "./test/mockApi";

const ADMIN: User = { id: 1, email: "admin@x.edu", role: "admin", full_name: "Admin" };

type S = { id: number; user_id: number; full_name: string; student_id: string | null; department: string; faculty: string; grade: number | null; email: string; year: number | null; role: string };
const student = (id: number, full_name: string, extra: Partial<S> = {}): S => ({
  id, user_id: id + 10, full_name, student_id: `2021${id}`, department: "CS", faculty: "Engineering",
  grade: 3, email: `s${id}@x.edu`, year: null, role: "student", ...extra,
});

function mockStudents() {
  const students = [student(1, "Ayşe Yılmaz"), student(2, "Mehmet Kaya"), student(3, "Admin", { email: "admin@x.edu", role: "admin" })];
  return mockApi(({ method, path, query, body }) => {
    if (path === "/api/v1/students" && method === "GET") {
      const q = (query.get("q") ?? "").toLowerCase();
      const items = students.filter((s) => !q || s.full_name.toLowerCase().includes(q) || s.email.includes(q));
      return { body: { items, total: items.length, page: Number(query.get("page") ?? 1), size: 20 } };
    }
    if (path === "/api/v1/students" && method === "POST") {
      const b = body as S & { password: string };
      if (students.some((s) => s.email === b.email)) return { status: 409, body: { code: "duplicate_user", message: "x" } };
      const s = student(9, b.full_name, { email: b.email, student_id: b.student_id, department: b.department, grade: b.grade });
      students.push(s);
      return { status: 201, body: s };
    }
    const m = path.match(/^\/api\/v1\/students\/(\d+)$/);
    if (m) {
      const i = students.findIndex((s) => s.id === Number(m[1]));
      if (method === "PATCH") {
        Object.assign(students[i], body);
        return { body: students[i] };
      }
      if (method === "DELETE") {
        if (students[i].email === "admin@x.edu") return { status: 409, body: { code: "not_student", message: "x" } };
        students.splice(i, 1);
        return { status: 204 };
      }
    }
    return { status: 404 };
  });
}

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App initialUser={ADMIN} />
    </MemoryRouter>,
  );
}

test("öğrenci listesi ve arama (adres çubuğundaki q ile açılır)", async () => {
  const calls = mockStudents();
  renderAt("/system-admin/students?q=ayşe");
  expect(await screen.findByText("Ayşe Yılmaz")).toBeInTheDocument();
  expect(screen.queryByText("Mehmet Kaya")).not.toBeInTheDocument();
  expect(screen.getByText("1 student")).toBeInTheDocument();
  expect(screen.getByText("20211 · CS · Engineering · Year 3")).toBeInTheDocument();
  expect(calls.find((c) => c.path === "/api/v1/students")!.query.get("q")).toBe("ayşe");

  await userEvent.clear(screen.getByRole("searchbox"));
  await userEvent.type(screen.getByRole("searchbox"), "zzz");
  expect(await screen.findByText("No students match your search.")).toBeInTheDocument();
});

test("öğrenci ekleme; aynı e-posta hatası çevrilir", async () => {
  const calls = mockStudents();
  renderAt("/system-admin/students");
  await screen.findByText("Ayşe Yılmaz");
  await userEvent.click(screen.getByRole("button", { name: "Add student" }));
  await userEvent.type(screen.getByLabelText("Email"), "s1@x.edu");
  await userEvent.type(screen.getByLabelText("Initial password"), "Parola123!");
  await userEvent.type(screen.getByLabelText("Full name"), "Zeynep Demir");
  await userEvent.selectOptions(screen.getByLabelText("Year"), "2");
  await userEvent.click(screen.getByRole("button", { name: "Create student" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("This email or student ID is already registered.");

  await userEvent.clear(screen.getByLabelText("Email"));
  await userEvent.type(screen.getByLabelText("Email"), "zeynep@x.edu");
  await userEvent.click(screen.getByRole("button", { name: "Create student" }));
  expect(await screen.findByText("Zeynep Demir was added. Login email: zeynep@x.edu.")).toBeInTheDocument();
  expect(await screen.findByText("Zeynep Demir")).toBeInTheDocument();
  const post = calls.filter((c) => c.method === "POST").at(-1)!;
  expect(post.body).toEqual({
    email: "zeynep@x.edu", password: "Parola123!", full_name: "Zeynep Demir",
    student_id: null, department: "General", faculty: "", grade: 2,
  });
});

test("öğrenci düzenleme ve silme; öğrenci olmayan hesap silinemez", async () => {
  const calls = mockStudents();
  renderAt("/system-admin/students");
  await userEvent.click(await screen.findByRole("button", { name: "Edit Mehmet Kaya" }));
  const form = screen.getByRole("form", { name: "Edit Mehmet Kaya" });
  const dept = within(form).getByLabelText("Department");
  expect(dept).toHaveValue("CS");
  await userEvent.clear(dept);
  await userEvent.type(dept, "EE");
  await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
  expect(await screen.findByText("Mehmet Kaya was updated.")).toBeInTheDocument();
  expect(calls.find((c) => c.method === "PATCH")!.body).toMatchObject({ department: "EE", grade: 3 });
  expect(await screen.findByText("20212 · EE · Engineering · Year 3")).toBeInTheDocument();

  const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
  // Yönetici/admin hesaplarında rol rozeti var, silme düğmesi yok (StudentOut.role)
  expect(screen.getByText("Admin", { selector: ".badge" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Delete Admin" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Delete Ayşe Yılmaz" }));
  expect(await screen.findByText("Ayşe Yılmaz was deleted.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Delete Ayşe Yılmaz" })).not.toBeInTheDocument();
  confirm.mockRestore();
});

test("öğrenciler sayfası yalnızca admin'e açık", async () => {
  mockStudents();
  render(
    <MemoryRouter initialEntries={["/system-admin/students"]}>
      <App initialUser={{ id: 2, email: "o@x.edu", role: "student", full_name: "Ö" }} />
    </MemoryRouter>,
  );
  expect(await screen.findByText("Access denied")).toBeInTheDocument();
});
