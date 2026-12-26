"""Configuration for EduTrack Student Management System."""
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "sms-dev-secret-change-in-prod-2026")
    DATABASE = os.environ.get("DATABASE_PATH") or (
        "/tmp/sms.db" if os.environ.get("VERCEL") else os.path.join(BASE_DIR, "instance", "sms.db")
    )
    APP_NAME = "Student Portal"
    INSTITUTION_NAME = ""
    CURRENT_TERM = "Fall 2026"
    CURRENCY_SYMBOL = "৳"

    DEFAULT_DEPARTMENTS = [
        ("CSE", "Computer Science & Engineering"),
        ("EEE", "Electrical & Electronic Engineering"),
        ("BBA", "Business Administration"),
        ("ENG", "English Literature & Linguistics"),
    ]

    # Standard 4.00 University Grading Scale (Bangladesh UGC)
    GRADING_SCALE = [
        (80, "A+", 4.00),
        (75, "A", 3.75),
        (70, "A-", 3.50),
        (65, "B+", 3.25),
        (60, "B", 3.00),
        (55, "B-", 2.75),
        (50, "C+", 2.50),
        (45, "C", 2.25),
        (40, "D", 2.00),
        (0, "F", 0.00),
    ]

    MARKS_MAX = {
        "attendance": 10,
        "assignment": 20,
        "midterm": 30,
        "final": 40,
    }
