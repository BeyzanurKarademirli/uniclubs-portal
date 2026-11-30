import { useId } from "react";
import { useTranslation } from "react-i18next";

/** 1-5 puan seçimi. Gerçek radio düğmeleri: klavye (ok tuşları) ve ekran okuyucu ile çalışır. */
export default function StarInput({
  value,
  onChange,
  legend,
}: {
  value: number;
  onChange: (v: number) => void;
  legend: string;
}) {
  const { t } = useTranslation();
  const name = useId();
  return (
    <fieldset className="star-input">
      <legend>{legend}</legend>
      <div className="star-input__options">
        {[1, 2, 3, 4, 5].map((n) => (
          <label key={n} className={n <= value ? "star-input__star star--full" : "star-input__star"}>
            <input
              type="radio"
              name={name}
              value={n}
              checked={value === n}
              onChange={() => onChange(n)}
              className="visually-hidden"
            />
            <span aria-hidden="true">★</span>
            <span className="visually-hidden">{t("ratings.starsN", { count: n })}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
