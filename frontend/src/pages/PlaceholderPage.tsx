import { useTranslation } from "react-i18next";
import EmptyState from "../components/EmptyState";

/** Henüz yapılmamış sayfalar için geçici içerik. */
export default function PlaceholderPage({ titleKey, modules }: { titleKey: string; modules: string }) {
  const { t } = useTranslation();
  return (
    <section>
      <h1>{t(titleKey)}</h1>
      <EmptyState title={t("placeholder.title")} description={t("placeholder.description", { modules })} />
    </section>
  );
}
