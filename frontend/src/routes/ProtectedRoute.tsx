import { Navigate, Outlet, useLocation } from "react-router";
import { useAuth, type Role } from "../auth/AuthContext";

/** Giriş yapmamış kullanıcıyı /login'e, yetkisiz rolü /403'e yönlendirir. */
export function ProtectedRoute({ roles }: { roles: Role[] }) {
  const { user } = useAuth();
  const location = useLocation();

  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  if (!roles.includes(user.role)) return <Navigate to="/403" replace />;
  return <Outlet />;
}

/** /login ve /register yalnızca ziyaretçi içindir. */
export function GuestOnlyRoute() {
  const { user } = useAuth();
  if (user) return <Navigate to="/dashboard" replace />;
  return <Outlet />;
}
