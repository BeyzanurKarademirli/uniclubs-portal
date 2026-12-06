import hashlib
from datetime import datetime, timedelta

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.clock import TR, now_tr, utcnow  # noqa: F401  (TR: geriye dönük içe aktarma yolu)
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate_scalars
from app.core.patch import changes_of
from app.core.permissions import authorize_club_manager, can_manage_club
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.events import repository as repo
from app.modules.events.models import Event
from app.modules.events.schemas import EventCreate, EventUpdate
from app.modules.registrations import repository as reg_repo


def start_of(e: Event) -> datetime:
    return datetime.combine(e.event_date, e.event_time)


def compute_status(e: Event, now: datetime | None = None) -> str:
    now = now or now_tr()
    start = start_of(e)
    if now < start:
        return "upcoming"
    return "ongoing" if now < start + timedelta(minutes=e.duration_minutes) else "past"


def status_of(e: Event, now: datetime | None = None) -> str:
    """Yanıtlarda kullanılan durum: her okumada saatten hesaplanır, veritabanına yazılmaz."""
    return compute_status(e, now)


def _norm(loc: str) -> str:
    return " ".join((loc or "").lower().split())


def find_conflicts(
    db: Session, location: str, start: datetime, minutes: int, exclude_id: int | None = None
) -> list[Event]:
    """Aynı yer + kesişen aralık (başlangıç < diğer bitiş ve bitiş > diğer başlangıç)."""
    loc = _norm(location)
    if not loc:
        return []
    end = start + timedelta(minutes=minutes)
    d = start.date()
    out = []
    for o in repo.approved_near(db, d):
        if o.id == exclude_id or _norm(o.location) != loc:
            continue
        o_start = start_of(o)
        if start < o_start + timedelta(minutes=o.duration_minutes) and end > o_start:
            out.append(o)
    return out


def _check_conflict(db, confirm, location, start, minutes, exclude_id=None) -> None:
    found = find_conflicts(db, location, start, minutes, exclude_id)
    if found and not confirm:
        db.rollback()
        raise AppError(
            409,
            "event_conflict",
            "Aynı yer ve saatte başka etkinlik var; onaylayarak kaydedebilirsiniz",
            [{"id": o.id, "title": o.title} for o in found],
        )


def _get(db: Session, event_id: int) -> Event:
    e = repo.get(db, event_id)
    if not e:
        raise AppError(404, "not_found", "Etkinlik bulunamadı")
    return e


def _can_manage(db: Session, user: User, e: Event) -> bool:
    """Okuma yetkisi (pasif kulübün yöneticisi kendi etkinliğini görebilir)."""
    return can_manage_club(user, repo.get_club(db, e.club_id), require_active=False)


def _authorize_write(db: Session, user: User, e: Event) -> None:
    """Yazma yetkisi: admin ya da kendi AKTİF kulübünün yöneticisi (#26)."""
    authorize_club_manager(user, repo.get_club(db, e.club_id))


def _manages_club(db: Session, user: User, club_id: int) -> bool:
    return can_manage_club(user, repo.get_club(db, club_id), require_active=False)


def get_visible(db: Session, event_id: int, user: User | None) -> Event:
    e = _get(db, event_id)
    if (e.is_approved and repo.club_is_public(e)) or (user and _can_manage(db, user, e)):
        return e
    if user and repo.club_is_public(e) and repo.has_student_ties(db, e.id, user.id):
        return e  # B2: yeniden onaya düşse bile kayıtlı/bekleyen öğrenci etkinliği görür
    raise AppError(404, "not_found", "Etkinlik bulunamadı")  # onaysız etkinlik görünmez


def list_events(
    db: Session,
    user: User | None,
    p: PageParams,
    *,
    club_id: int | None = None,
    status: str | None = None,
    q: str | None = None,
    archive: bool = False,
    include_pending: bool = False,
) -> tuple[list[Event], int]:
    # B4: herkese açık liste yalnızca onaylı etkinlikleri (aktif kulüplerin) gösterir. Panel
    # `include_pending=true` ister: admin hepsini, yönetici club_id ile kendi kulübünü görür.
    sees_pending = bool(
        include_pending
        and not archive
        and user
        and (user.role == "admin" or (club_id and _manages_club(db, user, club_id)))
    )
    stmt = repo.list_stmt(
        approved_only=not sees_pending,
        now=now_tr(),
        club_id=club_id,
        status=status,
        q=q,
        archive=archive,
    )
    return paginate_scalars(db, stmt, p)


def create(db: Session, user: User, data: EventCreate) -> Event:
    if user.role == "admin":
        if not data.club_id:
            raise AppError(422, "club_required", "club_id gerekli")
        club = repo.get_club(db, data.club_id)
    else:
        club = repo.club_managed_by(db, user.id)
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    authorize_club_manager(user, club)  # pasif kulüp yöneticisi etkinlik açamaz
    _check_conflict(
        db,
        data.confirm_conflict,
        data.location,
        datetime.combine(data.event_date, data.event_time),
        data.duration_minutes,
    )
    e = Event(
        club_id=club.id,
        **data.model_dump(exclude={"club_id", "gallery_url", "confirm_conflict"}),
        gallery_url=str(data.gallery_url) if data.gallery_url else None,
        is_approved=user.role == "admin",
    )
    e.status = compute_status(e)
    db.add(e)
    db.commit()
    return e


LOCKED_AFTER_PARTICIPATION = frozenset({"title", "event_date", "event_time", "duration_minutes"})
TIME_FIELDS = frozenset({"event_date", "event_time", "duration_minutes"})
# yönetici bunlardan birini değiştirirse onaylı etkinlik yeniden onaya düşer
REAPPROVAL_FIELDS = frozenset(
    {"title", "description", "location", "event_date", "event_time", "duration_minutes"}
)
# kayıtlılara haber verilen alanlar (içerik değişimi yeniden onay kuralıyla aynı küme)
NOTIFY_FIELDS = REAPPROVAL_FIELDS


def _notify_participants(
    db: Session, e: Event, type: str, title: str, body: str, url: str, key: str | None = None
) -> None:
    from app.modules.notifications.service import notify

    for uid in reg_repo.participant_user_ids(db, e.id):
        notify(db, uid, type, title, body, url, dedupe_key=f"{key}:{uid}" if key else None)


def update(
    db: Session, user: User, event_id: int, data: EventUpdate, request: Request | None = None
) -> Event:
    e = _get(db, event_id)
    _authorize_write(db, user, e)
    changes = changes_of(data, nullable=frozenset({"gallery_url"}))
    confirm = changes.pop("confirm_conflict", False)
    reason = changes.pop("override_reason", None)
    changed = {
        k
        for k, v in changes.items()
        if getattr(e, k) != (str(v) if k == "gallery_url" and v else v)
    }
    override: dict[str, dict[str, str]] = {}
    locked = changed & LOCKED_AFTER_PARTICIPATION
    if locked and repo.has_participation_records(db, event_id=e.id):
        # yoklama/sertifika kaydı olan etkinliğin adı veya zamanı değişirse sertifika yanlış olur;
        # yalnız sistem yöneticisi açık gerekçeyle düzeltebilir (D-025), kulüp yöneticisi asla.
        if user.role != "admin" or not reason:
            raise AppError(
                409,
                "event_locked",
                "Yoklaması veya sertifikası olan etkinliğin başlığı, tarihi, saati ve süresi "
                "değiştirilemez",
            )
        e = repo.lock(db, event_id) or e  # yoklama/sertifika üretimiyle serileşir
        _check_override_keeps_past(db, e, changes)
        override = {k: {"old": str(getattr(e, k)), "new": str(changes[k])} for k in sorted(locked)}
    if changes.get("max_participants") is not None:
        # kontenjan değişirken eşzamanlı kayıtlara karşı satır kilidi (FR-17)
        e = repo.lock(db, event_id) or e
        registered = reg_repo.registered_count(db, event_id)
        if changes["max_participants"] < registered:
            db.rollback()
            raise AppError(
                409,
                "capacity_below_registered",
                f"Kontenjan kayıtlı kişi sayısının ({registered}) altına indirilemez",
                [{"registered": registered}],
            )
    old_cap = e.max_participants
    before = _content_state(e)
    for k, v in changes.items():
        setattr(e, k, str(v) if k == "gallery_url" and v else v)
    if TIME_FIELDS & changed:
        # zaman/süre değişince açık yoklama penceresi eski saate göre kalmaz
        e.attendance_open_until = None
    if {"location", "event_date", "event_time", "duration_minutes"} & changes.keys():
        _check_conflict(db, confirm, e.location, start_of(e), e.duration_minutes, e.id)
    e.status = compute_status(e)
    if e.max_participants > old_cap and compute_status(e) == "upcoming":
        # kontenjan artınca bekleyenler sırayla kayda geçer (başlamış etkinlikte liste kapalı)
        from app.modules.registrations.service import promote_waiting

        db.flush()
        promote_waiting(db, e)
    if override:
        audit.log(
            db,
            user,
            "event.locked_override",
            "event",
            e.id,
            e.title,
            request,
            {"reason": reason, "changes": override},
        )
    _after_update_notifications(db, user, e, changed, before, overridden=bool(override))
    db.commit()
    return e


def _check_override_keeps_past(db: Session, e: Event, changes: dict) -> None:
    """R4-X-004: yoklaması/sertifikası olan etkinlik GERÇEKLEŞMİŞTİR; override yalnız yanlış
    girilmiş bilgiyi düzeltir, etkinliği geleceğe taşıyamaz. Yeni başlangıç şimdiden sonra
    olamaz; bitmiş etkinlik düzeltmeden sonra da bitmiş kalmalıdır (geçmiş içinde tarih/saat/süre
    düzeltmesi serbest). Aksi halde etkinlik "yaklaşan" görünür: kayıt iptali/yeniden kayıt
    yoklamayı siler, hesap kapatma yoklamalı kaydı iptal eder, sertifika doğrulama henüz olmamış
    tarihi "geçerli" gösterir, hatırlatma ve bildirimler yeniden gider."""
    start = datetime.combine(
        changes.get("event_date", e.event_date), changes.get("event_time", e.event_time)
    )
    end = start + timedelta(minutes=changes.get("duration_minutes", e.duration_minutes))
    now = now_tr()
    if start > now or (compute_status(e, now) == "past" and end > now):
        db.rollback()
        raise AppError(
            422,
            "override_future_date",
            "Yoklaması veya sertifikası olan etkinlik geleceğe taşınamaz: yeni başlangıç şimdiden "
            "sonra olamaz ve bitmiş etkinlik bitmiş kalmalıdır (yalnız geçmiş içinde düzeltme "
            "yapılabilir)",
        )


def _content_state(e: Event) -> str:
    return "|".join(
        str(x)
        for x in (
            e.title,
            e.description,
            e.location,
            e.event_date,
            e.event_time,
            e.duration_minutes,
        )
    )


def _reapproval_applies(db: Session, user: User, e: Event, changed: set[str]) -> bool:
    """Yeniden onay yalnızca henüz BAŞLAMAMIŞ, katılım (yoklama/sertifika) kaydı olmayan onaylı
    etkinlikte ve yönetici düzenlemesinde uygulanır (B1/B2): başlamış/bitmiş ya da sertifikalı
    etkinlik gizlenirse yoklama/sertifika akışı ve silme koruması bozulurdu.

    Kayıtlı/bekleyen öğrencisi olan etkinlik yine yeniden onaya düşer (içerik denetimi); bu
    kişiler etkinliği görmeye ve yoklamaya devam eder (`get_visible`, `attendance._event`).
    """
    return bool(
        e.is_approved
        and user.role != "admin"
        and REAPPROVAL_FIELDS & changed
        and compute_status(e) == "upcoming"
        and not repo.has_participation_records(db, event_id=e.id)
    )


def _after_update_notifications(
    db: Session, user: User, e: Event, changed: set[str], before: str, overridden: bool = False
) -> None:
    from app.modules.certificates.repository import holder_user_ids
    from app.modules.notifications.service import notify

    # Yinelenen bildirim anahtarı: eski + yeni içerik özeti (aynı düzenlemenin eşzamanlı
    # tekrarı tek bildirim üretir; farklı düzenlemeler kaybolmaz) ve dakika (A->B->A->B döngüsü).
    digest = hashlib.sha1(f"{before}=>{_content_state(e)}".encode()).hexdigest()[:12]
    minute = utcnow().strftime("%Y%m%d%H%M")
    if overridden:
        # Kilitli bilgi düzeltildi: bitmiş etkinlik dahil kayıtlılara ve sertifika sahiplerine
        # haber verilir (sertifika PDF'i parmak iziyle yeni bilgilerle yeniden üretilir).
        recipients = sorted(
            set(reg_repo.participant_user_ids(db, e.id)) | set(holder_user_ids(db, e.id))
        )
        when = f"{e.event_date:%d.%m.%Y} {e.event_time:%H:%M}"
        for uid in recipients:
            notify(
                db,
                uid,
                "event_updated",
                f"Etkinlik bilgisi düzeltildi: {e.title}",
                f"{when} · Sertifikanız varsa güncel bilgilerle yeniden üretilir.",
                f"/events/{e.id}",
                dedupe_key=f"event_override:{e.id}:{minute}:{digest}:{uid}",
            )
    elif NOTIFY_FIELDS & changed and compute_status(e) != "past":  # bitmiş etkinlik için yok
        when = f"{e.event_date:%d.%m.%Y} {e.event_time:%H:%M}"
        _notify_participants(
            db,
            e,
            "event_updated",
            f"Etkinlik güncellendi: {e.title}",
            f"{when} · {e.location}".strip(" ·"),
            f"/events/{e.id}",
            key=f"event_updated:{e.id}:{minute}:{digest}",
        )
    if _reapproval_applies(db, user, e, changed):
        # karar: onaylı etkinliğin içeriği yönetici tarafından değişirse yeniden onay gerekir
        e.is_approved = False
        for admin_id in repo.admin_user_ids(db):
            notify(
                db,
                admin_id,
                "event_review",
                f"Onay bekliyor (düzenlendi): {e.title}",
                "Onaylı etkinlik düzenlendi; yeniden onaylanana kadar herkese açık görünmez.",
                "/system-admin/events",
                dedupe_key=f"event_review:{e.id}:{minute}:{digest}:{admin_id}",
            )


def delete(db: Session, user: User, event_id: int, request: Request) -> None:
    e = _get(db, event_id)
    _authorize_write(db, user, e)
    if repo.has_participation_records(db, event_id=e.id):
        # sertifika doğrulama kaydı korunur (§13, FR-22): katılımı olan etkinlik silinmez
        raise AppError(
            409,
            "has_certificates",
            "Yoklaması veya sertifikası olan etkinlik silinemez; arşivde kalır",
        )
    audit.log(db, user, "event.delete", "event", e.id, e.title, request)
    from app.core.images import schedule_delete

    notify_cancelled(db, e)
    schedule_delete(db, e.image)  # dosya commit sonrası silinir
    db.delete(e)
    db.commit()


def notify_cancelled(db: Session, e: Event) -> None:
    """Silinen/reddedilen etkinliğin kayıtlı ve bekleyenlerine haber verir (commit çağırana ait)."""
    _notify_participants(
        db,
        e,
        "event_cancelled",
        f"Etkinlik iptal edildi: {e.title}",
        f"{e.event_date:%d.%m.%Y} {e.event_time:%H:%M} tarihli etkinlik kaldırıldı.",
        "/events",
    )


def approve(db: Session, admin: User, event_id: int, request: Request) -> Event:
    e = _get(db, event_id)
    e.is_approved = True
    audit.log(db, admin, "event.approve", "event", e.id, e.title, request)
    club = repo.get_club(db, e.club_id)
    if club and club.manager_id:
        from app.modules.notifications.service import notify

        notify(
            db,
            club.manager_id,
            "event_approved",
            f"Etkinliğiniz onaylandı: {e.title}",
            "",
            f"/events/{e.id}",
            dedupe_key=f"event_approved:{e.id}",
        )
    db.commit()
    return e


def get_manageable(db: Session, user: User, event_id: int) -> Event:
    e = _get(db, event_id)
    _authorize_write(db, user, e)
    return e
