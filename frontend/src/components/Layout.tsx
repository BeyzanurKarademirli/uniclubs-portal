import { useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router";
import { useTranslation } from "react-i18next";
import { useAuth } from "../auth/AuthContext";
import ChatWidget from "./ChatWidget";
import NotificationBell from "./NotificationBell";
import PageBackground, { VIDEO_PAGES } from "./PageBackground";

export default function Layout() {
  const { t } = useTranslation();
  const { user, logout } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  const [lastPath, setLastPath] = useState(location.pathname);

  // Sayfa değişince mobil menüyü kapat
  if (location.pathname !== lastPath) {
    setLastPath(location.pathname);
    setMenuOpen(false);
  }

  const links: { to: string; label: string }[] = [
    { to: "/", label: t("nav.home") },
    { to: "/clubs", label: t("nav.clubs") },
    { to: "/events", label: t("nav.events") },
    { to: "/announcements", label: t("nav.announcements") },
    { to: "/teams", label: t("nav.teams") },
  ];
  if (user) {
    links.push(
      { to: "/dashboard", label: t("nav.dashboard") },
      { to: "/messages", label: t("nav.messages") },
    );
  }
  if (user?.role === "club_manager") links.push({ to: "/club-admin", label: t("nav.clubAdmin") });
  if (user?.role === "admin") links.push({ to: "/system-admin", label: t("nav.systemAdmin") });

  return (
    <>
      <PageBackground />
      <a className="skip-link" href="#main">
        {t("app.skipToContent")}
      </a>
      <header
        className={`site-header${links.length > 7 ? " site-header--long" : ""}${user ? " site-header--auth" : ""}`}
      >
        <div className="container site-header__bar">
          <Link to="/" className="brand" aria-label={t("app.name")}>
            {/* Beyza'nın afişinden: mühür | UniClubs (kırpılmadan); parlama CSS'te (.brand__wordmark::after) */}
            <span className="brand__wordmark">
              <img
                src="/brand/uniclubs-logo-56.webp"
                srcSet="/brand/uniclubs-logo-56.webp 1x, /brand/uniclubs-logo-112.webp 2x, /brand/uniclubs-logo-168.webp 3x"
                alt=""
                width={243}
                height={56}
              />
            </span>
          </Link>
          <div className="site-header__tools">
            {user && <NotificationBell />}
            <button
              type="button"
              className="menu-toggle"
            aria-expanded={menuOpen}
            aria-controls="main-nav"
            onClick={() => setMenuOpen((o) => !o)}
          >
              {t("nav.menu")}
            </button>
          </div>
          <nav
            id="main-nav"
            aria-label={t("nav.mainNav")}
            className={`site-nav${menuOpen ? " site-nav--open" : ""}`}
          >
            <ul className="site-nav__links">
              {links.map((l) => (
                <li key={l.to}>
                  <NavLink to={l.to} end={l.to === "/"}>
                    {l.label}
                  </NavLink>
                </li>
              ))}
            </ul>
            <div className="site-nav__auth">
              {user ? (
                <>
                  {user.full_name && (
                    <span className="user-pill">
                      <span className="user-pill__greeting">{t("nav.greeting")}</span>
                      {/* lang="tr": büyük harf CSS'i Türkçe adlarda i → İ yapsın ("ÖĞRENCİ", "ÖĞRENCI" değil) */}
                      <Link to="/profile" className="user-pill__name" lang="tr">
                        {user.full_name.split(" ")[0]}
                      </Link>
                    </span>
                  )}
                  <button type="button" className="btn btn--ghost" onClick={() => void logout()}>
                    {t("nav.logout")}
                  </button>
                </>
              ) : (
                <>
                  <Link to="/login" className="btn btn--ghost">
                    {t("nav.login")}
                  </Link>
                  <Link to="/register" className="btn btn--primary">
                    {t("nav.register")}
                  </Link>
                </>
              )}
            </div>
          </nav>
        </div>
      </header>
      <main
        id="main"
        className={`container site-main${VIDEO_PAGES.includes(location.pathname) ? "" : " site-main--light"}`}
        tabIndex={-1}
      >
        <Outlet />
      </main>
      <ChatWidget />
      <footer className="site-footer">
        {/* Afişin alt satırı: platform adı + "Birlikte Daha Fazlası" imzası */}
        <div className="container site-footer__inner">
          <p className="site-footer__name">
            <span>{t("app.footerUniversity")}</span>
            <span>{t("app.footerPlatform")}</span>
          </p>
          <span className="site-footer__line" aria-hidden="true" />
          <Link to="/privacy" className="site-footer__privacy">
            {t("app.privacy")}
          </Link>
          <img
            className="site-footer__motto"
            src="/brand/birlikte-daha-fazlasi-48.webp"
            srcSet="/brand/birlikte-daha-fazlasi-48.webp 1x, /brand/birlikte-daha-fazlasi-96.webp 2x, /brand/birlikte-daha-fazlasi-144.webp 3x"
            alt={t("app.motto")}
            width={148}
            height={48}
          />
        </div>
      </footer>
    </>
  );
}
