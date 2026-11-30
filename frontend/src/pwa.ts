/**
 * Service worker kaydı (PWA, C önceliği). Yalnızca üretim derlemesinde çalışır;
 * geliştirmede önbellek Vite'ın anlık yenilemesini bozmasın diye kaydedilmez.
 */
export function registerServiceWorker(
  enabled: boolean = import.meta.env.PROD,
  nav: Navigator = navigator,
): Promise<ServiceWorkerRegistration | null> {
  if (!enabled || !("serviceWorker" in nav)) return Promise.resolve(null);
  return nav.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => null);
}
