import { useTranslation } from "react-i18next";
import { NavLink } from "react-router";

/** Sistem paneli alt menüsü. */
export default function SystemAdminNav() {
  const { t } = useTranslation();
  const links = [
    { to: "/system-admin", label: t("systemAdmin.nav.overview"), end: true },
    { to: "/system-admin/clubs", label: t("systemAdmin.nav.clubs") },
    { to: "/system-admin/events", label: t("systemAdmin.nav.events") },
    { to: "/system-admin/students", label: t("systemAdmin.nav.students") },
    { to: "/system-admin/audit", label: t("systemAdmin.nav.audit") },
  ];
  return (
    <nav className="subnav" aria-label={t("systemAdmin.nav.label")}>
      {links.map((l) => (
        <NavLink key={l.to} to={l.to} end={l.end} className="subnav__link">
          {l.label}
        </NavLink>
      ))}
    </nav>
  );
}
