import { useTranslation } from "react-i18next";
import SubNav from "../../components/SubNav";

/** Sistem paneli alt menüsü. */
export default function SystemAdminNav() {
  const { t } = useTranslation();
  return (
    <SubNav
      label={t("systemAdmin.nav.label")}
      links={[
        { to: "/system-admin", label: t("systemAdmin.nav.overview"), end: true },
        { to: "/system-admin/clubs", label: t("systemAdmin.nav.clubs") },
        { to: "/system-admin/events", label: t("systemAdmin.nav.events") },
        { to: "/system-admin/students", label: t("systemAdmin.nav.students") },
        { to: "/system-admin/reports", label: t("systemAdmin.nav.reports") },
        { to: "/system-admin/audit", label: t("systemAdmin.nav.audit") },
      ]}
    />
  );
}
