import { useTranslation } from "react-i18next";

/**
 * Ortalama puanın yıldız gösterimi (FR-24): dolu / yarım / boş yıldız, bir ondalık basamak.
 * Ekran okuyucuya "4.7 / 5, 3 değerlendirme" olarak okunur.
 */
export default function Stars({ average, count }: { average: number; count?: number }) {
  const { t } = useTranslation();
  const rounded = Math.round(average * 2) / 2; // en yakın yarım yıldız
  const label =
    count === undefined
      ? t("ratings.outOfFive", { avg: average.toFixed(1) })
      : t("ratings.label", { avg: average.toFixed(1), count });
  return (
    <span className="stars" role="img" aria-label={label}>
      <span aria-hidden="true">
        {[1, 2, 3, 4, 5].map((i) => (
          <span
            key={i}
            className={
              rounded >= i ? "star star--full" : rounded >= i - 0.5 ? "star star--half" : "star"
            }
          >
            ★
          </span>
        ))}
      </span>
      <span className="stars__value" aria-hidden="true">
        {average.toFixed(1)}
        {count !== undefined && ` (${count})`}
      </span>
    </span>
  );
}
