import { useEffect, useState } from "react";
import { useLocation } from "react-router";
import "./PageBackground.css";

/** Giriş/kayıt videosu: yatay (masaüstü) ve dikey (telefon) iki sürüm, her biri kapak fotoğrafıyla. */
const VIDEOS = {
  landscape: { name: "kampus", poster: "/backgrounds/kampus.jpg" },
  portrait: { name: "kampus-telefon", poster: "/backgrounds/kampus-telefon.jpg" },
} as const;
// WebM (VP9) önce: açık kaynak Chromium ve Firefox; MP4 (H.264): Safari ve diğerleri
const sources = (name: string) => [
  { src: `/backgrounds/${name}.webm`, type: "video/webm" },
  { src: `/backgrounds/${name}.mp4`, type: "video/mp4" },
];
/** Giriş/kayıt dışındaki sayfaların arkasındaki gün batımında havadan kampüs fotoğrafı (Beyza). */
const CAMPUS_PHOTO = "/backgrounds/kampus-gunbatimi.jpg";
/** Dikey ekranlar (telefon) için dikey kırpım. */
const CAMPUS_PHOTO_PORTRAIT = "/backgrounds/kampus-gunbatimi-telefon.jpg";
const PORTRAIT_QUERY = "(max-aspect-ratio: 4/5)";
const VIDEO_PAGES = ["/login", "/register"];

/**
 * Video "hareketi azalt" kapalıyken ve veri tasarrufu istenmediğinde oynar; aksi halde (veya
 * eski tarayıcıda) yalnızca kapak fotoğrafı görünür.
 */
export function shouldPlayVideo(win: Window = window): boolean {
  if (typeof win.matchMedia !== "function") return false;
  const nav = win.navigator as Navigator & { connection?: { saveData?: boolean } };
  if (nav.connection?.saveData) return false;
  return !win.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Dikey ekranda (telefon) dikey video, yatay ekranda yatay video. */
export function videoOrientation(win: Window = window): "portrait" | "landscape" {
  return typeof win.matchMedia === "function" && win.matchMedia(PORTRAIT_QUERY).matches
    ? "portrait"
    : "landscape";
}

/**
 * Sayfaların arka planı. Giriş ve kayıtta gündüzden geceye kampüs kapısı videosu; diğer
 * sayfalarda gün batımında havadan kampüs fotoğrafı, üstünde koyu bordo buzlu cam katmanı.
 * Süs amaçlıdır, ekran okuyucudan gizlidir.
 */
export default function PageBackground() {
  const { pathname } = useLocation();
  const [canPlay, setCanPlay] = useState(false);
  const [orientation, setOrientation] = useState<"portrait" | "landscape">("landscape");
  const isAuthPage = VIDEO_PAGES.includes(pathname);

  useEffect(() => {
    setCanPlay(shouldPlayVideo());
    setOrientation(videoOrientation());
    // Telefon yan çevrilince doğru sürüme geç
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia(PORTRAIT_QUERY);
    const onChange = () => setOrientation(mq.matches ? "portrait" : "landscape");
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, []);
  const video = VIDEOS[orientation];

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
        <video
          key={video.name}
          className="page-bg__media"
          poster={video.poster}
          autoPlay
          muted
          loop
          playsInline
          preload="auto"
        >
          {sources(video.name).map((v) => (
            <source key={v.type} src={v.src} type={v.type} />
          ))}
        </video>
      ) : (
        <img className="page-bg__media" src={video.poster} alt="" />
      )}
    </div>
  );
}
