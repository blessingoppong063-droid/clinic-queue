"""Create the demo staff account. Run once: python seed.py"""
from werkzeug.security import generate_password_hash

from app import create_app
from app.db import get_db

app = create_app()
with app.app_context():
    db = get_db()
    db.execute(
        "INSERT OR IGNORE INTO users (full_name, phone, password_hash, role) VALUES (?, ?, ?, ?)",
        ("Clinic Staff", "0200000000", generate_password_hash("staff123"), "staff"),
    )
    db.commit()
    print("Staff account ready -> phone: 0200000000  password: staff123")
