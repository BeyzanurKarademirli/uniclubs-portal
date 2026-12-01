import { useEffect, useState } from "react";
import "./PageBackground.css";

// WebM (VP9) önce: açık kaynak Chromium ve Firefox; MP4 (H.264): Safari ve diğerleri
const SOURCES = [
  { src: "/backgrounds/kampus.webm", type: "video/webm" },
  { src: "/backgrounds/kampus.mp4", type: "video/mp4" },
];
const POSTER = "/backgrounds/kampus.jpg";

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

/** Sayfaların arkasındaki kampüs görüntüsü (bordo katmanın altında). Süs amaçlıdır, ekran okuyucudan gizlidir. */
export default function PageBackground() {
  const [video, setVideo] = useState(false);

  useEffect(() => {
    setVideo(shouldPlayVideo());
  }, []);

  return (
    <div className="page-bg" aria-hidden="true">
      {video ? (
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
