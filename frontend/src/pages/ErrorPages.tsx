import { Link } from "react-router";
import { useTranslation } from "react-i18next";
import EmptyState from "../components/EmptyState";

function ErrorPage({ titleKey, textKey }: { titleKey: string; textKey: string }) {
  const { t } = useTranslation();
  return (
    <section>
      <h1>{t(titleKey)}</h1>
      <EmptyState
        title={t(textKey)}
        action={
          <Link to="/" className="btn btn--primary">
            {t("errors.backHome")}
          </Link>
        }
      />
    </section>
  );
}

export function ForbiddenPage() {
  return <ErrorPage titleKey="errors.forbiddenTitle" textKey="errors.forbiddenText" />;
}

export function NotFoundPage() {
  return <ErrorPage titleKey="errors.notFoundTitle" textKey="errors.notFoundText" />;
}
