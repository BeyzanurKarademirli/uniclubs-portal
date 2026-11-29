import { useTranslation } from "react-i18next";
import { ApiError } from "../api/client";

/** Backend hata kodunu çeviri metnine çevirir; bilinmeyen kodda sunucu mesajını gösterir. */
export function useApiError() {
  const { t, i18n } = useTranslation();
  return (e: unknown): string => {
    if (e instanceof ApiError) {
      const key = `apiErrors.${e.code}`;
      return i18n.exists(key) ? t(key) : e.message;
    }
    return t("apiErrors.network");
  };
}
