import { useCallback, useEffect, useState } from "react";
import { api, unwrap, type Schemas } from "../../api/client";

/** GET /admin/pending: onay bekleyen kulüp ve etkinlikler (etkinlikte kulüp adı da gelir). */
export type Pending = Schemas["PendingOut"];

export function usePending() {
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState<unknown>(null);
  const reload = useCallback(async () => {
    try {
      setPending(unwrap(await api.GET("/api/v1/admin/pending")));
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => {
    void reload();
  }, [reload]);
  return { pending, error, reload };
}
