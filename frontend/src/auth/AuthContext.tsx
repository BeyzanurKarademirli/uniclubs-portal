import { createContext, useContext, useState, type ReactNode } from "react";

export type Role = "student" | "club_manager" | "admin";

export interface User {
  id: number;
  name: string;
  role: Role;
}

interface AuthContextValue {
  user: User | null;
  setUser: (user: User | null) => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

/**
 * Backend hazır olana kadar giriş yapılmış kullanıcı yoktur.
 * Geliştirmede sayfaları rol ile denemek için frontend/.env.local içine
 * VITE_DEV_ROLE=student | club_manager | admin yazılabilir (yalnızca `npm run dev`).
 */
function devUser(): User | null {
  const role = import.meta.env.DEV ? import.meta.env.VITE_DEV_ROLE : undefined;
  if (role === "student" || role === "club_manager" || role === "admin") {
    return { id: 0, name: `Dev ${role}`, role };
  }
  return null;
}

export function AuthProvider({
  children,
  initialUser,
}: {
  children: ReactNode;
  initialUser?: User | null;
}) {
  const [user, setUser] = useState<User | null>(
    initialUser !== undefined ? initialUser : devUser(),
  );
  return <AuthContext.Provider value={{ user, setUser }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
