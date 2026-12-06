import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, SESSION_EXPIRED_EVENT, unwrap } from "../api/client";

export type Role = "student" | "club_manager" | "admin";

export interface User {
  id: number;
  email: string;
  role: Role;
  full_name: string | null;
  /** Kulüp yöneticisinin yönettiği kulüp; diğer roller ve kulüpsüz yöneticide null. */
  managed_club_id?: number | null;
}

export interface RegisterInput {
  email: string;
  password: string;
  full_name: string;
  student_id?: string;
}

interface AuthContextValue {
  user: User | null;
  /** İlk açılışta /users/me cevabı beklenirken true. */
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  /**
   * "registered": hesap açıldı ve giriş yapıldı. "verification_sent": backend e-posta
   * doğrulaması istiyor (202); kullanıcı bağlantıyı açana kadar giriş yapılmaz.
   */
  register: (data: RegisterInput) => Promise<RegisterResult>;
  logout: () => Promise<void>;
  /** Profil değişince /users/me'yi yeniden okur. */
  refresh: () => Promise<void>;
  /** Hesap silindikten sonra oturumu yerelde kapatır (backend çerezleri zaten siler). */
  clear: () => void;
}

export type RegisterResult = "registered" | "verification_sent";

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

async function fetchMe(): Promise<User | null> {
  try {
    const me = unwrap(await api.GET("/api/v1/users/me"));
    return {
      id: me.id,
      email: me.email,
      role: me.role as Role,
      full_name: me.full_name ?? null,
      managed_club_id: me.managed_club_id ?? null,
    };
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return null;
    throw e;
  }
}

export function AuthProvider({
  children,
  initialUser,
}: {
  children: ReactNode;
  /** Testler için: verilirse backend'e sorulmaz. */
  initialUser?: User | null;
}) {
  const [user, setUser] = useState<User | null>(initialUser ?? null);
  const [loading, setLoading] = useState(initialUser === undefined);

  useEffect(() => {
    if (initialUser !== undefined) return;
    fetchMe()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setLoading(false));
  }, [initialUser]);

  // Oturum süresi dolarsa kullanıcı çıkarılır; korumalı rota girişe yönlendirir (dönüş adresiyle).
  useEffect(() => {
    const onExpired = () => setUser(null);
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired);
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    unwrap(await api.POST("/api/v1/auth/login", { body: { email, password } }));
    setUser(await fetchMe());
  }, []);

  const register = useCallback(
    async (data: RegisterInput): Promise<RegisterResult> => {
      const created = unwrap(
        await api.POST("/api/v1/auth/register", {
          // department/faculty backend'de varsayılanlı; profil sayfasından sonra doldurulur.
          body: { ...data, department: "General", faculty: "" },
        }),
      );
      // 202: doğrulama açık; yanıt hesap var olsa da olmasa da aynıdır, giriş denenmez.
      if ("status" in created && created.status === "verification_sent") {
        return "verification_sent";
      }
      await login(data.email, data.password);
      return "registered";
    },
    [login],
  );

  // Yalnız bu cihaz (D-025); tüm cihazlar için profilde "Sign out of all devices".
  const logout = useCallback(async () => {
    try {
      await api.POST("/api/v1/auth/logout");
    } finally {
      setUser(null);
    }
  }, []);

  const refresh = useCallback(async () => {
    setUser(await fetchMe());
  }, []);

  const clear = useCallback(() => setUser(null), []);

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout, refresh, clear }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
