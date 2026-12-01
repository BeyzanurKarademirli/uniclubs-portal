import { useCallback, useEffect, useState } from "react";
import { api, unwrap, type Schemas } from "../../api/client";

/** Admin tüm kulüpleri (onaysızlar dahil) görür. */
export function useAllClubs() {
  const [clubs, setClubs] = useState<Schemas["ClubOut"][] | null>(null);
  const reload = useCallback(async () => {
    try {
      setClubs(unwrap(await api.GET("/api/v1/clubs", { params: { query: { size: 100, include_inactive: true } } })).items);
    } catch {
      setClubs([]);
    }
  }, []);
  useEffect(() => {
    void reload();
  }, [reload]);
  const names = Object.fromEntries((clubs ?? []).map((c) => [c.id, c.name])) as Record<number, string>;
  return { clubs, names, reload };
}
