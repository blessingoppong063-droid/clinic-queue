import re
from datetime import date, datetime
from functools import wraps

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import sms
from .db import get_db

bp = Blueprint("main", __name__)

SERVICES = ["General consultation", "Dental", "Pharmacy", "Lab test"]
PHONE_RE = re.compile(r"^\+?\d{9,13}$")


# ---------- helpers ----------
def today():
    return date.today().isoformat()


def now():
    return datetime.now().isoformat(timespec="seconds")


def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def login_required(role=None):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = current_user()
            if user is None:
                return redirect(url_for("main.login"))
            if role and user["role"] != role:
                flash("Staff access only.")
                return redirect(url_for("main.index"))
            return view(*args, **kwargs)

        return wrapper

    return decorator


def get_settings():
    return get_db().execute("SELECT * FROM clinic_settings WHERE id = 1").fetchone()


def waiting_entries():
    return get_db().execute(
        "SELECT * FROM queue_entries WHERE queue_date = ? AND status = 'waiting' "
        "ORDER BY queue_number",
        (today(),),
    ).fetchall()


def active_entry(user_id):
    return get_db().execute(
        "SELECT * FROM queue_entries WHERE user_id = ? AND queue_date = ? "
        "AND status IN ('waiting', 'called') ORDER BY id DESC LIMIT 1",
        (user_id, today()),
    ).fetchone()


def now_serving():
    row = get_db().execute(
        "SELECT queue_number FROM queue_entries WHERE queue_date = ? AND status = 'called' "
        "ORDER BY called_at DESC, id DESC LIMIT 1",
        (today(),),
    ).fetchone()
    return row["queue_number"] if row else None


def position_and_eta(entry):
    """FR-3.1 / FR-3.2: place in line and estimated wait in minutes."""
    if entry["status"] != "waiting":
        return 0, 0
    ahead = sum(1 for e in waiting_entries() if e["queue_number"] < entry["queue_number"])
    return ahead + 1, ahead * get_settings()["avg_consult_minutes"]


def notify(phone, message):
    """FR-4.x: send an SMS and log the outcome. Skips entries with no phone."""
    if not phone:
        return
    ok = sms.send_sms(phone, message)
    db = get_db()
    db.execute(
        "INSERT INTO notification_log (phone, message, sent_at, success) VALUES (?, ?, ?, ?)",
        (phone, message, now(), 1 if ok else 0),
    )
    db.commit()


def add_to_queue(name, phone, service, user_id=None):
    db = get_db()
    number = db.execute(
        "SELECT COALESCE(MAX(queue_number), 0) + 1 FROM queue_entries WHERE queue_date = ?",
        (today(),),
    ).fetchone()[0]
    db.execute(
        "INSERT INTO queue_entries (user_id, name, phone, service_type, queue_number, "
        "queue_date, joined_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, name, phone, service, number, today(), now()),
    )
    db.commit()
    notify(phone, f"Clinic Queue: you are #{number} for {service}. We will text you when your turn is near.")
    return number


# ---------- public + auth ----------
@bp.route("/")
def index():
    user = current_user()
    if user:
        return redirect(url_for("main.staff" if user["role"] == "staff" else "main.dashboard"))
    return render_template("index.html", serving=now_serving(), waiting=len(waiting_entries()),
                           paused=bool(get_settings()["is_paused"]))


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        if not name or not PHONE_RE.match(phone) or len(password) < 6:
            flash("Enter your name, a valid phone number, and a password of 6+ characters.")
        else:
            db = get_db()
            if db.execute("SELECT 1 FROM users WHERE phone = ?", (phone,)).fetchone():
                flash("That phone number is already registered.")
            else:
                db.execute(
                    "INSERT INTO users (full_name, phone, password_hash) VALUES (?, ?, ?)",
                    (name, phone, generate_password_hash(password)),
                )
                db.commit()
                flash("Account created. Please log in.")
                return redirect(url_for("main.login"))
    return render_template("register.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE phone = ?", (phone,)).fetchone()
        if row and check_password_hash(row["password_hash"], password):
            session.clear()
            session["user_id"] = row["id"]
            return redirect(url_for("main.index"))
        flash("Wrong phone number or password.")
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("main.index"))


# ---------- patient ----------
@bp.route("/dashboard")
@login_required()
def dashboard():
    user = current_user()
    entry = active_entry(user["id"])
    position, eta = position_and_eta(entry) if entry else (None, None)
    return render_template(
        "dashboard.html", entry=entry, position=position, eta=eta,
        serving=now_serving(), services=SERVICES,
    )


@bp.route("/join", methods=["POST"])
@login_required()
def join():
    user = current_user()
    service = request.form.get("service", "")
    if service not in SERVICES:
        flash("Choose a service.")
    elif active_entry(user["id"]):
        flash("You are already in the queue.")  # FR-2.3
    else:
        number = add_to_queue(user["full_name"], user["phone"], service, user["id"])
        flash(f"You joined the queue. Your number is #{number}.")
    return redirect(url_for("main.dashboard"))


@bp.route("/cancel", methods=["POST"])
@login_required()
def cancel():
    user = current_user()
    entry = active_entry(user["id"])
    if entry:
        db = get_db()
        db.execute("UPDATE queue_entries SET status = 'cancelled' WHERE id = ?", (entry["id"],))
        db.commit()
        flash("Your queue entry was cancelled.")
    return redirect(url_for("main.dashboard"))


# ---------- staff ----------
@bp.route("/staff")
@login_required("staff")
def staff():
    entries = get_db().execute(
        "SELECT * FROM queue_entries WHERE queue_date = ? ORDER BY queue_number", (today(),)
    ).fetchall()
    counts = {r["status"]: r["n"] for r in get_db().execute(
        "SELECT status, COUNT(*) AS n FROM queue_entries WHERE queue_date = ? GROUP BY status",
        (today(),)).fetchall()}
    return render_template(
        "staff.html", entries=entries, settings=get_settings(), counts=counts,
        serving=now_serving(), services=SERVICES,
    )


@bp.route("/staff/call-next", methods=["POST"])
@login_required("staff")
def call_next():
    settings = get_settings()
    if settings["is_paused"]:
        flash("The queue is paused. Resume it to call patients.")
        return redirect(url_for("main.staff"))
    waiting = waiting_entries()
    if not waiting:
        flash("No patients are waiting.")
        return redirect(url_for("main.staff"))
    first = waiting[0]
    db = get_db()
    db.execute(
        "UPDATE queue_entries SET status = 'called', called_at = ? WHERE id = ?",
        (now(), first["id"]),
    )
    db.commit()
    notify(first["phone"], f"Clinic Queue: it is your turn (#{first['queue_number']}). Please come in.")
    # FR-4.2: warn the patient who is now exactly `threshold` places away
    remaining = waiting[1:]
    idx = settings["notify_threshold"]
    if 1 <= idx <= len(remaining):
        near = remaining[idx - 1]
        notify(near["phone"], f"Clinic Queue: {idx - 1} people are ahead of you. Please head to the clinic.")
    flash(f"Called #{first['queue_number']} ({first['name']}).")
    return redirect(url_for("main.staff"))


@bp.route("/staff/entry/<int:entry_id>/<action>", methods=["POST"])
@login_required("staff")
def entry_action(entry_id, action):
    statuses = {"served": "served", "no-show": "no-show", "cancel": "cancelled"}
    if action in statuses:
        db = get_db()
        db.execute("UPDATE queue_entries SET status = ? WHERE id = ?", (statuses[action], entry_id))
        db.commit()
    return redirect(url_for("main.staff"))


@bp.route("/staff/walk-in", methods=["POST"])
@login_required("staff")
def walk_in():
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()
    service = request.form.get("service", "")
    if not name or service not in SERVICES or (phone and not PHONE_RE.match(phone)):
        flash("Enter a name, a service, and (optionally) a valid phone number.")
    else:
        number = add_to_queue(name, phone, service)
        flash(f"Walk-in added as #{number}.")
    return redirect(url_for("main.staff"))


@bp.route("/staff/pause", methods=["POST"])
@login_required("staff")
def pause():
    db = get_db()
    db.execute("UPDATE clinic_settings SET is_paused = 1 - is_paused WHERE id = 1")
    db.commit()
    return redirect(url_for("main.staff"))


@bp.route("/staff/settings", methods=["POST"])
@login_required("staff")
def settings():
    try:
        avg = int(request.form["avg_consult_minutes"])
        threshold = int(request.form["notify_threshold"])
        if avg < 1 or threshold < 1:
            raise ValueError
    except (KeyError, ValueError):
        flash("Enter whole numbers of 1 or more.")
    else:
        db = get_db()
        db.execute(
            "UPDATE clinic_settings SET avg_consult_minutes = ?, notify_threshold = ? WHERE id = 1",
            (avg, threshold),
        )
        db.commit()
        flash("Settings saved.")
    return redirect(url_for("main.staff"))
