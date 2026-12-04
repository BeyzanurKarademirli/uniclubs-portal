import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { api, unwrap, type Schemas } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import EmptyState from "../../components/EmptyState";
import SubNav from "../../components/SubNav";
import { useApiError } from "../../hooks/useApiError";
import "../../styles/admin.css";
import "./ClubAdmin.css";

export type Club = Schemas["ClubOut"];
export type Flash = { kind: "error" | "success"; text: string } | null;

/** Kulüp paneli alt menüsü. Mesajlar ve analitik backend'i hazır olunca eklenecek. */
function ClubAdminNav() {
  const { t } = useTranslation();
  return (
    <SubNav
      label={t("clubAdmin.nav.label")}
      links={[
        { to: "/club-admin", label: t("clubAdmin.nav.overview"), end: true },
        { to: "/club-admin/events", label: t("clubAdmin.nav.events") },
        { to: "/club-admin/members", label: t("clubAdmin.nav.members") },
        { to: "/club-admin/announcements", label: t("clubAdmin.nav.announcements") },
        { to: "/club-admin/meetings", label: t("clubAdmin.nav.meetings") },
        { to: "/club-admin/messages", label: t("clubAdmin.nav.messages") },
        { to: "/club-admin/analytics", label: t("clubAdmin.nav.analytics") },
      ]}
    />
  );
}

/**
 * Kulüp paneli sayfalarının ortak iskeleti: başlık, alt menü ve yöneticinin kulübü
 * (/users/me > managed_club_id). Kulübü olmayan yöneticiye bilgi mesajı gösterilir.
 */
export default function ClubAdminShell({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: (club: Club, reloadClub: () => Promise<void>) => ReactNode;
}) {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { user } = useAuth();
  const clubId = user?.managed_club_id ?? null;
  const [club, setClub] = useState<Club | null>(null);
  const [error, setError] = useState<unknown>(null);

  const reloadClub = useCallback(async () => {
    if (!clubId) return;
    try {
      setClub(unwrap(await api.GET("/api/v1/clubs/{club_id}", { params: { path: { club_id: clubId } } })));
    } catch (e) {
      setError(e);
    }
  }, [clubId]);

  useEffect(() => {
    void reloadClub();
  }, [reloadClub]);

  return (
    <section>
      <div className="page-heading">
        <h1>{title}</h1>
        {club && action}
      </div>
      <ClubAdminNav />
      {!clubId ? (
        <EmptyState title={t("clubAdmin.noClubTitle")} description={t("clubAdmin.noClubText")} />
      ) : error ? (
        <p className="alert alert--error" role="alert">
          {errorText(error)}
        </p>
      ) : !club ? (
        <p role="status">{t("common.loading")}</p>
      ) : (
        children(club, reloadClub)
      )}
    </section>
  );
}

/** İşlem sonucu mesajı (başarı: status, hata: alert). */
export function FlashMessage({ msg }: { msg: Flash }) {
  if (!msg) return null;
  return (
    <p className={`alert alert--${msg.kind}`} role={msg.kind === "error" ? "alert" : "status"}>
      {msg.text}
    </p>
  );
}

/** Ortak işlem çalıştırıcı: meşgul durumu, başarı / hata mesajı. */
export function useAction() {
  const errorText = useApiError();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Flash>(null);
  async function run(action: () => Promise<string | null>): Promise<boolean> {
    setBusy(true);
    setMsg(null);
    try {
      const text = await action();
      if (text) setMsg({ kind: "success", text });
      return true;
    } catch (e) {
      setMsg({ kind: "error", text: errorText(e) });
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { busy, msg, setMsg, run };
}
