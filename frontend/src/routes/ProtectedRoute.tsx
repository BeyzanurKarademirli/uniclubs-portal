import { useTranslation } from "react-i18next";
import { Navigate, Outlet, useLocation } from "react-router";
import { useAuth, type Role } from "../auth/AuthContext";

function Loading() {
  const { t } = useTranslation();
  return <p role="status">{t("common.loading")}</p>;
}

/**
 * Giriş yapmamış kullanıcıyı /login'e, yetkisiz rolü /403'e yönlendirir.
 * Dönüş adresi sorgu parametreleriyle birlikte saklanır (ör. QR'daki ?t=).
 */
export function ProtectedRoute({ roles }: { roles: Role[] }) {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) return <Loading />;
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  if (!roles.includes(user.role)) return <Navigate to="/403" replace />;
  return <Outlet />;
}

/** /login ve /register yalnızca ziyaretçi içindir; giriş yapınca geldiği sayfaya döner. */
export function GuestOnlyRoute() {
  const { user, loading } = useAuth();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from;

  if (loading) return <Loading />;
  if (user) return <Navigate to={from && from.startsWith("/") ? from : "/dashboard"} replace />;
  return <Outlet />;
}
