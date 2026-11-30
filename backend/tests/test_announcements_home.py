from io import BytesIO

from PIL import Image
from sqlalchemy import select

from app.modules.announcements.models import Announcement
from app.modules.auth.models import Student
from app.modules.events.models import EventRating, EventRegistration
from tests.conftest import login, mk_club, mk_student
from tests.test_registrations import mk_event


def world(db):
    ma = mk_student(db, "ma@x.edu", "club_manager")
    mb = mk_student(db, "mb@x.edu", "club_manager")
    mk_student(db, "adm@x.edu", "admin")
    mk_student(db, "s@x.edu", name="Ali")
    return mk_club(db, "A", ma), mk_club(db, "B", mb)


def ann(**kw):
    return {"title": "Duyuru", "content": "İçerik", **kw}


def test_manager_posts_for_own_club_only_club_id_ignored(client, db_session):
    a, b = world(db_session)
    h = login(client, "ma@x.edu")
    r = client.post("/api/v1/announcements", json=ann(club_id=b.id), headers=h)
    assert r.status_code == 201 and r.json()["club_id"] == a.id


def test_manager_cannot_post_school_but_admin_can(client, db_session):
    world(db_session)
    h = login(client, "ma@x.edu")
    assert (
        client.post(
            "/api/v1/announcements", json=ann(announcement_type="school"), headers=h
        ).status_code
        == 403
    )
    h = login(client, "adm@x.edu")
    r = client.post("/api/v1/announcements", json=ann(announcement_type="school"), headers=h)
    assert r.status_code == 201 and r.json()["club_id"] is None


def test_admin_club_type_needs_club_id(client, db_session):
    a, _ = world(db_session)
    h = login(client, "adm@x.edu")
    assert client.post("/api/v1/announcements", json=ann(), headers=h).status_code == 422
    assert (
        client.post("/api/v1/announcements", json=ann(club_id=a.id), headers=h).status_code == 201
    )


def test_student_and_visitor_cannot_post(client, db_session):
    world(db_session)
    assert client.post("/api/v1/announcements", json=ann()).status_code == 401
    h = login(client, "s@x.edu")
    assert client.post("/api/v1/announcements", json=ann(), headers=h).status_code == 403


def test_other_manager_cannot_edit_or_delete(client, db_session):
    world(db_session)
    ha = login(client, "ma@x.edu")
    aid = client.post("/api/v1/announcements", json=ann(), headers=ha).json()["id"]
    hb = login(client, "mb@x.edu")
    assert (
        client.patch(f"/api/v1/announcements/{aid}", json={"title": "Hack"}, headers=hb).status_code
        == 403
    )
    assert client.delete(f"/api/v1/announcements/{aid}", headers=hb).status_code == 403
    ha = login(client, "ma@x.edu")
    assert (
        client.patch(f"/api/v1/announcements/{aid}", json={"title": "Yeni"}, headers=ha).json()[
            "title"
        ]
        == "Yeni"
    )
    assert client.delete(f"/api/v1/announcements/{aid}", headers=ha).status_code == 204


def test_manager_cannot_edit_school_announcement(client, db_session):
    world(db_session)
    ah = login(client, "adm@x.edu")
    aid = client.post(
        "/api/v1/announcements", json=ann(announcement_type="general"), headers=ah
    ).json()["id"]
    mh = login(client, "ma@x.edu")
    assert (
        client.patch(f"/api/v1/announcements/{aid}", json={"title": "Hack"}, headers=mh).status_code
        == 403
    )


def test_unpublished_hidden_from_public(client, db_session):
    world(db_session)
    h = login(client, "ma@x.edu")
    aid = client.post("/api/v1/announcements", json=ann(is_published=False), headers=h).json()["id"]
    assert client.get("/api/v1/announcements").json()["total"] == 0  # B4: varsayılan liste
    assert client.get("/api/v1/announcements?include_drafts=true").json()["total"] == 1
    client.cookies.clear()
    assert client.get("/api/v1/announcements").json()["total"] == 0
    assert client.get(f"/api/v1/announcements/{aid}").status_code == 404


def test_list_filter_by_type(client, db_session):
    a, _ = world(db_session)
    h = login(client, "adm@x.edu")
    client.post("/api/v1/announcements", json=ann(announcement_type="general"), headers=h)
    client.post("/api/v1/announcements", json=ann(club_id=a.id), headers=h)
    assert client.get("/api/v1/announcements?type=general").json()["total"] == 1
    assert client.get(f"/api/v1/announcements?club_id={a.id}").json()["total"] == 1


def test_fr08_recruiting_opens_auto_announcement_once(client, db_session):
    a, _ = world(db_session)
    h = login(client, "ma@x.edu")
    client.patch(f"/api/v1/clubs/{a.id}", json={"is_recruiting": True}, headers=h)
    client.patch(f"/api/v1/clubs/{a.id}", json={"is_recruiting": True}, headers=h)  # değişmedi
    client.patch(f"/api/v1/clubs/{a.id}", json={"is_core_team_recruiting": True}, headers=h)
    titles = [x.title for x in db_session.scalars(select(Announcement).order_by(Announcement.id))]
    assert len(titles) == 2 and "üye alımı" in titles[0] and "çekirdek ekip" in titles[1]
    slides = client.get("/api/v1/stats/home").json()["slides"]
    assert len(slides) == 2


def test_home_slides_limited_to_newest_20(client, db_session):
    world(db_session)
    h = login(client, "adm@x.edu")
    for i in range(23):
        client.post(
            "/api/v1/announcements",
            json=ann(title=f"Duyuru {i:02d}", announcement_type="general"),
            headers=h,
        )
    slides = client.get("/api/v1/stats/home").json()["slides"]
    assert len(slides) == 20 and slides[0]["title"] == "Duyuru 22"


def _attend(db, ev, email, name=None):
    sid = db.scalar(select(Student.id).join(Student.user).where(Student.email == email))
    db.add(EventRegistration(event_id=ev.id, student_id=sid, attended=True))
    return sid


def test_home_stats_top3_consistent(client, db_session):
    a, b = world(db_session)
    e1 = mk_event(db_session, a, days=-2)
    e2 = mk_event(db_session, b, days=-3)
    for i in range(3):
        mk_student(db_session, f"p{i}@x.edu")
    s1 = _attend(db_session, e1, "p0@x.edu")
    s2 = _attend(db_session, e1, "p1@x.edu")
    s3 = _attend(db_session, e2, "p2@x.edu")
    db_session.add_all(
        [
            EventRating(event_id=e1.id, student_id=s1, score=5),
            EventRating(event_id=e1.id, student_id=s2, score=4),
            EventRating(event_id=e2.id, student_id=s3, score=3),
        ]
    )
    db_session.commit()
    out = client.get("/api/v1/stats/home").json()
    assert out["top_rated_events"][0] == {
        "id": e1.id,
        "title": "E",
        "club_id": a.id,
        "average_rating": 4.5,
        "rating_count": 2,
    }
    assert [x["id"] for x in out["top_rated_events"]] == [e1.id, e2.id]
    assert out["popular_events"][0]["registrations"] == 2
    assert (
        out["top_rated_clubs"][0]["id"] == a.id
        and out["top_rated_clubs"][0]["average_rating"] == 4.5
    )
    assert out["counts"]["clubs"] == 2


def test_popular_clubs_and_my_clubs(client, db_session):
    a, b = world(db_session)
    for e in ("s@x.edu",):
        h = login(client, e)
        client.post(f"/api/v1/clubs/{a.id}/join", headers=h)
    mk_student(db_session, "t@x.edu")
    h = login(client, "t@x.edu")
    client.post(f"/api/v1/clubs/{a.id}/join", headers=h)
    client.post(f"/api/v1/clubs/{b.id}/join", headers=h)
    out = client.get("/api/v1/stats/home").json()
    assert out["popular_clubs"][0] == {"id": a.id, "name": "A", "members": 2}
    page = client.get("/api/v1/students/me/clubs").json()
    assert [c["name"] for c in page["items"]] == ["A", "B"] and page["total"] == 2
    client.cookies.clear()
    assert client.get("/api/v1/students/me/clubs").status_code == 401


def test_home_stats_cache_ttl(client, db_session):
    from app.core.config import get_settings
    from app.modules.stats import service

    cfg = get_settings()
    cfg.STATS_CACHE_SECONDS = 300
    service.clear_cache()
    try:
        from sqlalchemy import insert

        from app.modules.clubs.models import Club

        a, _ = world(db_session)
        assert client.get("/api/v1/stats/home").json()["counts"]["clubs"] == 2
        # ORM dışı (izlenmeyen) değişiklik: TTL dolana kadar önbellekten gelir
        db_session.execute(insert(Club).values(name="Ham", is_approved=True))
        db_session.commit()
        assert client.get("/api/v1/stats/home").json()["counts"]["clubs"] == 2  # önbellekten
        # ana sayfayı etkileyen ORM değişikliği commit edilince önbellek hemen temizlenir
        mk_club(db_session, "C")
        assert client.get("/api/v1/stats/home").json()["counts"]["clubs"] == 4
    finally:
        cfg.STATS_CACHE_SECONDS = 0
        service.clear_cache()


# ---------- görsel yükleme (TM10) ----------
def png_bytes(size=(50, 50), fmt="PNG"):
    buf = BytesIO()
    Image.new("RGB", size, "red").save(buf, format=fmt)
    return buf.getvalue()


def test_logo_upload_validates_and_serves(client, db_session):
    a, b = world(db_session)
    h = login(client, "ma@x.edu")
    r = client.post(
        f"/api/v1/clubs/{a.id}/logo", files={"file": ("x.png", png_bytes(), "image/png")}, headers=h
    )
    assert r.status_code == 200 and r.json()["logo"].startswith("/media/images/clubs/")
    assert client.get(r.json()["logo"]).status_code == 200
    # başka kulüp / sahte dosya / büyük dosya
    assert (
        client.post(
            f"/api/v1/clubs/{b.id}/logo",
            files={"file": ("x.png", png_bytes(), "image/png")},
            headers=h,
        ).status_code
        == 403
    )
    bad = client.post(
        f"/api/v1/clubs/{a.id}/logo",
        files={"file": ("x.png", b"<?php evil ?>", "image/png")},
        headers=h,
    )
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_image"
    big = client.post(
        f"/api/v1/clubs/{a.id}/logo",
        files={"file": ("x.png", b"0" * (5 * 1024 * 1024 + 10), "image/png")},
        headers=h,
    )
    assert big.status_code == 413


def test_gif_rejected_and_replace_deletes_old(client, db_session):
    from pathlib import Path

    from app.core.images import images_root

    a, _ = world(db_session)
    h = login(client, "ma@x.edu")
    assert (
        client.post(
            f"/api/v1/clubs/{a.id}/logo",
            files={"file": ("x.gif", png_bytes(fmt="GIF"), "image/gif")},
            headers=h,
        ).status_code
        == 422
    )
    u1 = client.post(
        f"/api/v1/clubs/{a.id}/logo", files={"file": ("a.png", png_bytes(), "image/png")}, headers=h
    ).json()["logo"]
    u2 = client.post(
        f"/api/v1/clubs/{a.id}/logo", files={"file": ("b.png", png_bytes(), "image/png")}, headers=h
    ).json()["logo"]
    root = Path(images_root())
    assert (
        not (root / u1.split("/media/images/")[1]).exists()
        and (root / u2.split("/media/images/")[1]).exists()
    )


def test_large_image_resized(client, db_session):
    from pathlib import Path

    from app.core.images import images_root

    a, _ = world(db_session)
    h = login(client, "ma@x.edu")
    url = client.post(
        f"/api/v1/clubs/{a.id}/logo",
        files={"file": ("a.png", png_bytes((3000, 2000)), "image/png")},
        headers=h,
    ).json()["logo"]
    with Image.open(Path(images_root()) / url.split("/media/images/")[1]) as im:
        assert max(im.size) == 1600


def test_event_and_announcement_image_upload(client, db_session):
    a, b = world(db_session)
    ev = mk_event(db_session, a, days=3)
    h = login(client, "ma@x.edu")
    assert (
        client.post(
            f"/api/v1/events/{ev.id}/image",
            files={"file": ("a.jpg", png_bytes(fmt="JPEG"), "image/jpeg")},
            headers=h,
        )
        .json()["image"]
        .endswith(".jpg")
    )
    aid = client.post("/api/v1/announcements", json=ann(), headers=h).json()["id"]
    assert client.post(
        f"/api/v1/announcements/{aid}/image",
        files={"file": ("a.png", png_bytes(), "image/png")},
        headers=h,
    ).json()["image"]
    hb = login(client, "mb@x.edu")
    assert (
        client.post(
            f"/api/v1/events/{ev.id}/image",
            files={"file": ("a.png", png_bytes(), "image/png")},
            headers=hb,
        ).status_code
        == 403
    )


def test_certificates_dir_not_served(client):
    assert client.get("/media/certificates/x.pdf").status_code == 404
