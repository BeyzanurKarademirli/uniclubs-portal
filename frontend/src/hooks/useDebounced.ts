import { useEffect, useState } from "react";

/** Değer değişmeyi bıraktıktan `ms` sonra güncellenir (arama kutusu için). */
export function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return debounced;
}
