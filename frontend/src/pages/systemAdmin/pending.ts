import { useCallback, useEffect, useState } from "react";
import { api, unwrap } from "../../api/client";

/** GET /admin/pending (backend şemasız döndürür; app/modules/admin/service.py). */
export type Pending = {
  clubs: { id: number; name: string; category: string }[];
  events: { id: number; title: string; club_id: number; event_date: string; event_time: string }[];
};

export function usePending() {
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState<unknown>(null);
  const reload = useCallback(async () => {
    try {
      setPending(unwrap(await api.GET("/api/v1/admin/pending")) as unknown as Pending);
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => {
    void reload();
  }, [reload]);
  return { pending, error, reload };
}
