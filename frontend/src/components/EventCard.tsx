import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import type { Schemas } from "../api/client";
import { dateParts, shortTime } from "../utils/format";
import EventStatusBadge from "./EventStatusBadge";
import StatusBadge from "./StatusBadge";
import Stars from "./Stars";

type Event = Schemas["EventOut"];

/** Etkinlik kartı (doküman Bölüm 14: ortak bileşen). */
export default function EventCard({ event }: { event: Event }) {
  const { i18n } = useTranslation();
  const { day, month } = dateParts(event.event_date, i18n.language);
  return (
    <article className="card event-card">
      <Link to={`/events/${event.id}`} className="event-card__link">
        <span className="event-card__date" aria-hidden="true">
          <span className="event-card__day">{day}</span>
          <span className="event-card__month">{month}</span>
        </span>
        <div className="event-card__body">
          <h2 className="event-card__title">{event.title}</h2>
          <p className="event-card__meta">
            <span className="visually-hidden">{event.event_date} </span>
            {shortTime(event.event_time)} · {event.location}
            {event.club_name && ` · ${event.club_name}`}
          </p>
          <p className="club-card__meta">
            <EventStatusBadge status={event.status} />
            {event.my_status === "registered" && <StatusBadge status="registered" />}
            {event.my_status === "waiting" && event.my_position != null && (
              <StatusBadge status="waiting" position={event.my_position} />
            )}
            {event.status === "upcoming" &&
              event.my_status == null &&
              event.registered_count >= event.max_participants && <StatusBadge status="full" />}
            {event.rating_count > 0 && event.average_rating != null && (
              <Stars average={event.average_rating} count={event.rating_count} />
            )}
          </p>
        </div>
      </Link>
    </article>
  );
}
