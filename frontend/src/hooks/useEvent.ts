import { useCallback, useEffect, useState } from "react";
import { api, unwrap, type Schemas } from "../api/client";

/**
 * Tek bir etkinliği yükler. Yanıt görüntüleyenin durumunu da taşır (my_status, my_position,
 * my_attended) ve doluluğu (registered_count). reload(): kayıt/puan sonrası yeniden çeker;
 * dönen söz yeni veri yazılınca biter.
 */
export function useEvent(eventId: number) {
  const [event, setEvent] = useState<Schemas["EventOut"] | null>(null);
  const [error, setError] = useState<unknown>(null);

  const fetchEvent = useCallback(
    async () =>
      unwrap(await api.GET("/api/v1/events/{event_id}", { params: { path: { event_id: eventId } } })),
    [eventId],
  );

  useEffect(() => {
    let active = true;
    fetchEvent()
      .then((e) => active && setEvent(e))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [fetchEvent]);

  const reload = useCallback(async () => {
    try {
      setEvent(await fetchEvent());
    } catch (e) {
      setError(e);
    }
  }, [fetchEvent]);
  return { event, error, reload };
}
