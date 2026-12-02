"""Set up your logins and a realistic demo queue. Run once: python seed.py

Creates:
  * your own patient account, added to today's queue automatically (as #7)
  * a front-desk staff account (phone 0200000000) so you can call patients
  * eight demo patients already in the queue around you
"""
import getpass
import os
import re
import secrets
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash

from app import create_app
from app.db import get_db

STAFF_PHONE = "0200000000"
PHONE_RE = re.compile(r"^\+?\d{9,13}$")

# queue order: (name, phone, service, status) -- "ME" is replaced by you
QUEUE = [
    ("Kojo Asante", "0240000001", "Pharmacy", "served"),
    ("Ama Serwaa", "0240000002", "General consultation", "served"),
    ("Yaw Darko", "0240000003", "Dental", "called"),
    ("Akosua Frimpong", "0240000004", "General consultation", "waiting"),
    ("Esi Quartey", "0240000005", "Lab test", "waiting"),
    ("Samuel Tetteh", "0240000006", "Pharmacy", "waiting"),
    ("ME", None, "General consultation", "waiting"),
    ("Adwoa Pokuaa", "0240000008", "Dental", "waiting"),
    ("Fiifi Mensimah", "0240000009", "General consultation", "waiting"),
]


def ask(label, env, hidden=False, min_len=0):
    value = os.environ.get(env)
    while not value:
        value = (getpass.getpass if hidden else input)(label).strip()
        if len(value) < min_len:
            print(f"Use at least {min_len} characters.")
            value = ""
    return value


def ask_password(label, env):
    value = os.environ.get(env)
    while not value:
        first = getpass.getpass(f"{label} (8+ characters, hidden as you type): ")
        if len(first) < 8:
            print("Too short. Use at least 8 characters.")
            continue
        if first != getpass.getpass("Type it again: "):
            print("Those did not match. Try again.")
            continue
        value = first
    return value


app = create_app()
with app.app_context():
    db = get_db()

    name = ask("Your name: ", "ADMIN_NAME", min_len=2)
    phone = ask("Your phone number (your login): ", "ADMIN_PHONE")
    if not PHONE_RE.match(phone) or phone == STAFF_PHONE or phone.startswith("024000000"):
        raise SystemExit("Use your own valid phone number (not one of the demo numbers).")
    password = ask_password("Choose your password", "ADMIN_PASSWORD")
    staff_pw = os.environ.get("STAFF_PASSWORD") or getpass.getpass(
        "Front-desk staff password (press Enter to reuse yours): ") or password
    if len(staff_pw) < 8:
        raise SystemExit("The staff password needs at least 8 characters.")

    now = datetime.now()
    stamp = now.isoformat(timespec="seconds")
    today = now.date().isoformat()

    def upsert_user(full_name, user_phone, pw, role):
        db.execute(
            "INSERT INTO users (full_name, phone, password_hash, role) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(phone) DO UPDATE SET full_name = excluded.full_name, "
            "password_hash = excluded.password_hash, role = excluded.role",
            (full_name, user_phone, generate_password_hash(pw), role))
        return db.execute("SELECT id FROM users WHERE phone = ?", (user_phone,)).fetchone()["id"]

    my_id = upsert_user(name, phone, password, "patient")
    upsert_user("Front Desk", STAFF_PHONE, staff_pw, "staff")

    if db.execute("SELECT COUNT(*) FROM queue_entries WHERE queue_date = ?", (today,)).fetchone()[0]:
        print("\nToday's queue already has people, so I left it alone.")
    else:
        total = len(QUEUE)
        for number, (who, who_phone, service, status) in enumerate(QUEUE, start=1):
            if who == "ME":
                uid, who, who_phone = my_id, name, phone
            else:  # demo patients get random passwords nobody knows
                uid = upsert_user(who, who_phone, secrets.token_urlsafe(24), "patient")
            joined = (now - timedelta(minutes=(total - number) * 8 + 5)).isoformat(timespec="seconds")
            called = None
            if status in ("served", "called"):
                called = (now - timedelta(minutes=(total - number) * 8 - (2 if status == "called" else 6))
                          ).isoformat(timespec="seconds")
            db.execute(
                "INSERT INTO queue_entries (user_id, name, phone, service_type, queue_number, "
                "queue_date, status, joined_at, called_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (uid, who, who_phone, service, number, today, status, joined, called))
        print("\nAdded 9 people to today's queue, with you at #7.")
    db.commit()
    print(f"Patient login: {phone} (your password)")
    print(f"Front desk login: {STAFF_PHONE} (staff password)")
