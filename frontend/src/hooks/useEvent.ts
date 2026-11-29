import { useEffect, useState } from "react";
import { api, unwrap, type Schemas } from "../api/client";

/** Tek bir etkinliği yükler (başlık vb. göstermek için). */
export function useEvent(eventId: number) {
  const [event, setEvent] = useState<Schemas["EventOut"] | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let active = true;
    api
      .GET("/api/v1/events/{event_id}", { params: { path: { event_id: eventId } } })
      .then((r) => active && setEvent(unwrap(r)))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [eventId]);

  return { event, error };
}
