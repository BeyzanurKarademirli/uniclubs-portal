import { useTranslation } from "react-i18next";
import { useApiError } from "../../hooks/useApiError";
import PendingEvents from "./PendingEvents";
import SystemAdminNav from "./SystemAdminNav";
import { usePending } from "./pending";
import { useAllClubs } from "./useClubNames";
import "../../styles/admin.css";
import "./SystemAdmin.css";

/** Etkinlik onayları (M24): kulüplerin oluşturduğu etkinlikler yayından önce onaylanır. */
export default function SystemEventsPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { pending, error, reload } = usePending();
  const { names } = useAllClubs();
  return (
    <section>
      <h1>{t("pages.systemAdminEvents")}</h1>
      <SystemAdminNav />
      <p className="field-hint">{t("systemAdmin.eventsIntro")}</p>
      {error ? (
        <p className="alert alert--error">{errorText(error)}</p>
      ) : !pending ? (
        <p role="status">{t("common.loading")}</p>
      ) : (
        <PendingEvents events={pending.events} clubNames={names} onChange={reload} />
      )}
    </section>
  );
}
