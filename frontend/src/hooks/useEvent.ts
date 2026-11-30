import { useCallback, useEffect, useState } from "react";
import { api, unwrap, type Schemas } from "../api/client";

/** Tek bir etkinliği yükler. reload(): puan vb. değişince yeniden çekmek için. */
export function useEvent(eventId: number) {
  const [event, setEvent] = useState<Schemas["EventOut"] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let active = true;
    api
      .GET("/api/v1/events/{event_id}", { params: { path: { event_id: eventId } } })
      .then((r) => active && setEvent(unwrap(r)))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [eventId, version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { event, error, reload };
}
