import { useEffect, useState } from "react";
import { useLocation } from "react-router";
import "./PageBackground.css";

// WebM (VP9) önce: açık kaynak Chromium ve Firefox; MP4 (H.264): Safari ve diğerleri
const SOURCES = [
  { src: "/backgrounds/kampus.webm", type: "video/webm" },
  { src: "/backgrounds/kampus.mp4", type: "video/mp4" },
];
const POSTER = "/backgrounds/kampus.jpg";
/** Giriş ve kayıt dışındaki sayfaların arkasındaki havadan kampüs fotoğrafı. */
const CAMPUS_PHOTO = "/backgrounds/kampus-hava.jpg";
/** Dikey ekranlar (telefon) için Beyza'nın hazırladığı dikey fotoğraf. */
const CAMPUS_PHOTO_PORTRAIT = "/backgrounds/kampus-hava-telefon.jpg";
const PORTRAIT_QUERY = "(max-aspect-ratio: 4/5)";
const VIDEO_PAGES = ["/login", "/register"];

/**
 * Video yalnızca geniş ekranda, hareket azaltma kapalıyken ve veri tasarrufu istenmediğinde oynar;
 * diğer durumlarda (telefon, eski tarayıcı) yalnızca kapak fotoğrafı görünür.
 */
export function shouldPlayVideo(win: Window = window): boolean {
  if (typeof win.matchMedia !== "function") return false;
  const nav = win.navigator as Navigator & { connection?: { saveData?: boolean } };
  if (nav.connection?.saveData) return false;
  return (
    win.matchMedia("(min-width: 700px)").matches &&
    !win.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * Sayfaların arkasındaki kampüs görüntüsü (bordo katmanın altında). Giriş ve kayıtta gündüzden
 * geceye kapı videosu, diğer sayfalarda havadan kampüs fotoğrafı. Süs amaçlıdır, ekran okuyucudan gizlidir.
 */
export default function PageBackground() {
  const { pathname } = useLocation();
  const [canPlay, setCanPlay] = useState(false);
  const isAuthPage = VIDEO_PAGES.includes(pathname);

  useEffect(() => {
    setCanPlay(shouldPlayVideo());
  }, []);

  if (!isAuthPage) {
    return (
      <div className="page-bg page-bg--photo" aria-hidden="true">
        <picture>
          <source media={PORTRAIT_QUERY} srcSet={CAMPUS_PHOTO_PORTRAIT} />
          <img className="page-bg__media" src={CAMPUS_PHOTO} alt="" />
        </picture>
      </div>
    );
  }

  return (
    <div className="page-bg" aria-hidden="true">
      {canPlay ? (
        <video className="page-bg__media" poster={POSTER} autoPlay muted loop playsInline preload="auto">
          {SOURCES.map((v) => (
            <source key={v.type} src={v.src} type={v.type} />
          ))}
        </video>
      ) : (
        <img className="page-bg__media" src={POSTER} alt="" />
      )}
    </div>
  );
}
