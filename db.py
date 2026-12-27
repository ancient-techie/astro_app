"""
Storage layer for saved birth details.
------------------------------------
Why this file exists: on Render (and most free PaaS tiers) the web
service's local disk is NOT guaranteed to survive a redeploy or a
restart after the app spins down from inactivity - a plain SQLite file
sitting next to app.py would quietly get wiped. To make the same code
work both locally and in production:

  - Locally (no DATABASE_URL set) it falls back to a SQLite file,
    local.db, right next to this script - zero setup for development.
  - In production, set the DATABASE_URL environment variable to a
    *hosted* database (e.g. Render's own PostgreSQL, or a free
    external one like Neon/Supabase) and the exact same code stores
    data there instead - which persists independently of the web
    service's disk, so it survives redeploys and spin-down/spin-up.

Render (and Heroku) hand out connection strings that start with
"postgres://"; SQLAlchemy 1.4+/2.x require "postgresql://", so that
prefix is rewritten automatically below.
"""

import logging
import os
import re
from datetime import datetime

from sqlalchemy import (create_engine, text, Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker
from sqlalchemy.pool import NullPool

_DEFAULT_SQLITE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "local.db")

# DATABASE_URL is what this app has always read. POSTGRES_URL is the name the
# Neon integration on Vercel also writes. This project's integration was set
# up with the prefix "ASTRO_", so it wrote ASTRO_DATABASE_URL (the pooled
# address) instead: the first of these that is set wins.
_URL_NAMES = ("DATABASE_URL", "POSTGRES_URL", "ASTRO_DATABASE_URL", "ASTRO_POSTGRES_URL")
_raw_url = next((os.environ[k] for k in _URL_NAMES if os.environ.get(k, "").strip()), "").strip()
if not _raw_url:
    _raw_url = f"sqlite:///{_DEFAULT_SQLITE_PATH}"
elif _raw_url.startswith("postgres://"):
    _raw_url = _raw_url.replace("postgres://", "postgresql://", 1)
# SQLAlchemy 2.1 made psycopg 3 the default driver for a bare "postgresql://";
# the driver installed here is psycopg2 (requirements.txt), so name it.
if _raw_url.startswith("postgresql://"):
    _raw_url = _raw_url.replace("postgresql://", "postgresql+psycopg2://", 1)

BACKEND = "sqlite" if _raw_url.startswith("sqlite") else "postgresql"

# On Vercel each function instance is short-lived and frozen between requests,
# so a pool would hold connections Neon has already closed. NullPool opens one
# per request and closes it after - Neon's own pooler (the "-pooler" host in
# its connection string) does the pooling on its side. Elsewhere a normal pool;
# pool_pre_ping reconnects if a connection went stale while the app slept.
_engine_args = {"pool_pre_ping": True, "future": True}
if BACKEND == "postgresql" and os.environ.get("VERCEL"):
    _engine_args = {"poolclass": NullPool, "future": True}
engine = create_engine(_raw_url, **_engine_args)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)
Base = declarative_base()


class User(Base):
    """One person who signs in. Charts are not stored: each is worked out
    afresh from a Profile's birth details, as for a guest."""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String(320), unique=True, nullable=False, index=True)
    name = Column(String(200))
    google_sub = Column(String(255), unique=True)   # Google's stable id for the account
    created_at = Column(DateTime, default=datetime.utcnow)
    last_login_at = Column(DateTime, default=datetime.utcnow)

    profiles = relationship("Profile", back_populates="user", cascade="all, delete-orphan")


class Profile(Base):
    """One person's birth details, saved by a user: themselves or family."""
    __tablename__ = "profiles"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    relation = Column(String(30), default="self")   # self, spouse, son, daughter, father, mother, other
    is_self = Column(Boolean, default=False)         # the one the site opens on
    city = Column(String(200))
    dob = Column(String(10))   # "YYYY-MM-DD", as the form sends it
    tob = Column(String(5))    # "HH:MM"
    lat = Column(String(50))
    lng = Column(String(50))
    tz = Column(String(100))
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User", back_populates="profiles")


class LoginCode(Base):
    """A 6-digit sign-in code emailed to someone. Only a keyed hash of the
    code is kept, so a copy of the database cannot be used to sign in."""
    __tablename__ = "login_codes"

    id = Column(Integer, primary_key=True)
    email = Column(String(320), nullable=False, index=True)
    code_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    expires_at = Column(DateTime, nullable=False)
    attempts = Column(Integer, default=0)   # wrong guesses so far
    used = Column(Boolean, default=False)


class BirthRecord(Base):
    __tablename__ = "birth_records"

    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)
    city = Column(String(200))
    dob = Column(String(10))   # "YYYY-MM-DD", stored as the form sends it
    tob = Column(String(5))    # "HH:MM"
    lat = Column(String(50))
    lng = Column(String(50))
    tz = Column(String(100))
    style = Column(String(10), default="south")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class LifeReport(Base):
    """One chart's written life report (life_report.py): the whole report,
    both languages, as JSON. Keyed by the birth itself, not by a person or
    an account - the same chart reads the same whoever casts it. The place
    is kept as numbers so a lookup can allow a little give in it."""
    __tablename__ = "life_reports"

    id = Column(Integer, primary_key=True)
    dob = Column(String(10), nullable=False, index=True)   # "YYYY-MM-DD"
    tob = Column(String(5), nullable=False)                # "HH:MM"
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    tz = Column(String(100))
    content = Column(Text, nullable=False)                 # the report, as JSON
    source = Column(String(30), default="seed")            # seed (life_reports/), or whatever wrote it
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


def init_db():
    """Create the tables that don't exist yet. Safe to call every startup.

    A database that can't be reached must not take the whole site down with
    it - charts need no database - so a failure is logged and the app starts
    anyway; only saving is affected until the database answers again.
    """
    # Two instances starting at once can both find a table missing and both
    # create it; the loser gets a duplicate-key error from Postgres. A second
    # try then finds the table there and has nothing left to do.
    import time
    for attempt in (1, 2):
        try:
            Base.metadata.create_all(bind=engine)
            return True
        except Exception as exc:   # noqa: BLE001 - any driver error, logged and survived
            if attempt == 1:
                time.sleep(0.5)
                continue
            logging.getLogger(__name__).warning("database unavailable at startup (%s): %s", BACKEND, exc)
    return False


def status():
    """Which database is in use and whether it answers - never the address."""
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        return {"database": BACKEND, "ok": True}
    except Exception:   # noqa: BLE001
        return {"database": BACKEND, "ok": False}


def _row_to_dict(row):
    return {
        "id": row.id,
        "name": row.name,
        "city": row.city,
        "date": row.dob,
        "time": row.tob,
        "lat": row.lat,
        "lng": row.lng,
        "tz": row.tz,
        "style": row.style,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def save_birth_record(form):
    """Insert a new saved record, or update the existing one for the same
    person (matched on name + city + date of birth + time of birth) so that
    regenerating the same chart repeatedly doesn't pile up duplicates.
    Returns the record id.
    """
    session = SessionLocal()
    try:
        existing = (
            session.query(BirthRecord)
            .filter_by(name=form["name"], city=form["city"], dob=form["date"], tob=form["time"])
            .first()
        )
        if existing:
            existing.lat = form["lat"]
            existing.lng = form["lng"]
            existing.tz = form["tz"]
            existing.style = form["style"]
            existing.updated_at = datetime.utcnow()
            session.commit()
            return existing.id

        record = BirthRecord(
            name=form["name"],
            city=form["city"],
            dob=form["date"],
            tob=form["time"],
            lat=form["lat"],
            lng=form["lng"],
            tz=form["tz"],
            style=form["style"],
        )
        session.add(record)
        session.commit()
        return record.id
    finally:
        session.close()


def import_birth_records(rows):
    """Copy saved charts from an older database (rows as dicts with the
    BirthRecord columns, timestamps as ISO strings), keeping their dates.
    A chart already here - same name, city, date and time of birth - is
    skipped, so running it twice adds nothing. Returns how many were added.
    """
    session = SessionLocal()
    try:
        if BACKEND == "postgresql":
            # Two cold starts can run this at once; one waits for the other.
            session.execute(text("SELECT pg_advisory_xact_lock(724011)"))
        added = 0
        for r in rows:
            if session.query(BirthRecord).filter_by(
                    name=r["name"], city=r.get("city"), dob=r.get("dob"), tob=r.get("tob")).first():
                continue
            when = {k: datetime.fromisoformat(r[k]) for k in ("created_at", "updated_at") if r.get(k)}
            session.add(BirthRecord(**{k: r.get(k) for k in
                                       ("name", "city", "dob", "tob", "lat", "lng", "tz", "style")}, **when))
            added += 1
        session.commit()
        return added
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def list_birth_records():
    """All saved records, most recently saved first."""
    session = SessionLocal()
    try:
        rows = session.query(BirthRecord).order_by(BirthRecord.updated_at.desc()).all()
        return [_row_to_dict(r) for r in rows]
    finally:
        session.close()


def get_birth_record(record_id):
    session = SessionLocal()
    try:
        row = session.get(BirthRecord, record_id)
        return _row_to_dict(row) if row else None
    finally:
        session.close()


# ---------------------------------------------------------------------------
# A signed-in user's saved people (Profile): "Save details" on the home page
# writes here, and My account lists them. Every call takes the user's id, so
# one account can never read or delete another's.
# ---------------------------------------------------------------------------

def _profile_to_dict(row):
    return {"id": row.id, "name": row.name, "relation": row.relation, "city": row.city,
            "date": row.dob, "time": row.tob, "lat": row.lat, "lng": row.lng, "tz": row.tz,
            "updated_at": row.updated_at}


GUEST_NAME = re.compile(r"^Guest (\d+)$")


def _guest_name(session, user_id, form):
    """The name for a chart saved without one: the Guest already saved with
    these very birth details (so saving it twice keeps one entry), else the
    next number after the highest Guest the user has - Guest 1, Guest 2..."""
    rows = session.query(Profile).filter_by(user_id=user_id).all()
    taken = []
    for r in rows:
        m = GUEST_NAME.match(r.name or "")
        if not m:
            continue
        if (r.dob, r.tob, r.lat, r.lng) == (form["date"], form["time"], form["lat"], form["lng"]):
            return r.name
        taken.append(int(m.group(1)))
    return f"Guest {max(taken, default=0) + 1}"


def save_profile(user_id, form):
    """Add a person to the user's saved charts, or refresh the one already
    saved with the same name, date and time of birth. A chart with no name
    is saved as the next "Guest N". Returns (id, name)."""
    session = SessionLocal()
    try:
        if not form.get("name"):
            form = dict(form, name=_guest_name(session, user_id, form))
        row = (session.query(Profile)
               .filter_by(user_id=user_id, name=form["name"], dob=form["date"], tob=form["time"])
               .first())
        if row is None:
            row = Profile(user_id=user_id, name=form["name"], dob=form["date"], tob=form["time"])
            session.add(row)
        row.city, row.lat, row.lng, row.tz = form["city"], form["lat"], form["lng"], form["tz"]
        row.updated_at = datetime.utcnow()
        session.commit()
        return row.id, row.name
    finally:
        session.close()


def list_profiles(user_id):
    session = SessionLocal()
    try:
        rows = (session.query(Profile).filter_by(user_id=user_id)
                .order_by(Profile.updated_at.desc()).all())
        return [_profile_to_dict(r) for r in rows]
    finally:
        session.close()


def get_profile(user_id, profile_id):
    """One saved person, or None - matched on both ids, so a user can only
    ever read their own."""
    session = SessionLocal()
    try:
        row = session.query(Profile).filter_by(user_id=user_id, id=profile_id).first()
        return _profile_to_dict(row) if row else None
    finally:
        session.close()


def delete_profile(user_id, profile_id):
    """True if the user had that profile and it is gone now."""
    session = SessionLocal()
    try:
        n = session.query(Profile).filter_by(user_id=user_id, id=profile_id).delete()
        session.commit()
        return bool(n)
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Life reports (life_report.py). Looked up by date and time, then by place
# within a tolerance, because two geocoders never agree on a town to the
# fourth decimal.
# ---------------------------------------------------------------------------

class DashaReport(Base):
    """One chart's dasha report (the results page's Dasa tab): a reading of
    each Maha Dasha, both languages, as JSON. Keyed and stored exactly like
    LifeReport, so every report function below takes either model."""
    __tablename__ = "dasha_reports"

    id = Column(Integer, primary_key=True)
    dob = Column(String(10), nullable=False, index=True)
    tob = Column(String(5), nullable=False)
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    tz = Column(String(100))
    content = Column(Text, nullable=False)
    source = Column(String(30), default="seed")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


REPORT_MODELS = {"life": LifeReport, "dasha": DashaReport}


def _life_rows(session, dob, tob, lat, lng, tolerance, model=LifeReport):
    rows = session.query(model).filter_by(dob=dob, tob=tob).all()
    return [r for r in rows if abs(r.lat - lat) <= tolerance and abs(r.lng - lng) <= tolerance]


def dedupe_life_reports(model=LifeReport):
    """One row per birth: several server instances starting at once can
    each seed the same report. Keeps a row written another way (an import,
    an API call) over a seeded one, else the oldest; returns rows removed."""
    session = SessionLocal()
    try:
        rows = session.query(model).order_by(model.id).all()
        keep, removed = {}, 0
        for r in sorted(rows, key=lambda r: (r.source == "seed", r.id)):
            key = (r.dob, r.tob, round(r.lat, 2), round(r.lng, 2))
            if key in keep:
                session.delete(r)
                removed += 1
            else:
                keep[key] = r.id
        session.commit()
        return removed
    finally:
        session.close()


def count_life_reports(model=LifeReport):
    """Counts only, for the status check: rows, distinct births (date, time
    and place to 0.01 deg) and rows per source; None when the database
    cannot be read."""
    session = SessionLocal()
    try:
        rows = session.query(model.dob, model.tob, model.lat, model.lng, model.source).all()
    except Exception:   # noqa: BLE001
        return None
    finally:
        session.close()
    births = {(r.dob, r.tob, round(r.lat, 2), round(r.lng, 2)) for r in rows}
    sources = {}
    for r in rows:
        sources[r.source or "?"] = sources.get(r.source or "?", 0) + 1
    return {"rows": len(rows), "births": len(births), "sources": sources}


def find_life_report(form, tolerance, model=LifeReport):
    """The stored report for these birth details (the nearest place, if more
    than one is in range), as the dict that was saved; None if none."""
    import json
    session = SessionLocal()
    try:
        lat, lng = float(form["lat"]), float(form["lng"])
        rows = _life_rows(session, form["date"], form["time"], lat, lng, tolerance, model)
        if not rows:
            return None
        rows.sort(key=lambda r: (r.lat - lat) ** 2 + (r.lng - lng) ** 2)
        return json.loads(rows[0].content)
    finally:
        session.close()


def save_life_report(report, source, replace_source=None, tolerance=0.01, model=LifeReport):
    """Store a report for report["birth"]. A row already there for the same
    birth is updated only when it came from `replace_source` (so start-up
    seeding never overwrites a report written another way); returns True if
    anything was written."""
    import json
    birth = report["birth"]
    content = json.dumps(report, ensure_ascii=False, sort_keys=True)
    session = SessionLocal()
    try:
        lat, lng = float(birth["lat"]), float(birth["lng"])
        rows = _life_rows(session, birth["date"], birth["time"], lat, lng, tolerance, model)
        if rows:
            row = rows[0]
            if row.content == content or (replace_source and row.source != replace_source):
                return False
            row.content, row.source, row.tz = content, source, birth.get("tz")
            row.updated_at = datetime.utcnow()
        else:
            session.add(model(dob=birth["date"], tob=birth["time"], lat=lat, lng=lng,
                                   tz=birth.get("tz"), content=content, source=source))
        session.commit()
        return True
    finally:
        session.close()
