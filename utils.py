"""Shared utility functions: auth decorators, CSRF, grading, and CSV export."""
import csv
import io
import secrets
from functools import wraps
from flask import Response, abort, flash, redirect, request, session, url_for
from config import Config
from database import get_db


def get_csrf_token():
    """Return (and lazily create) the current session's CSRF token."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(24)
    return session["csrf_token"]


def verify_csrf():
    """Validate CSRF token on state-changing POST requests."""
    token = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    if not expected or not secrets.compare_digest(token, expected):
        abort(403, description="Invalid or missing CSRF token. Please refresh and try again.")


def login_required(view):
    """Require an authenticated session."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access this page.", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def role_required(*allowed_roles):
    """Require the logged-in user to have one of the specified roles."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if "user_id" not in session:
                flash("Please log in to access this page.", "warning")
                return redirect(url_for("login", next=request.path))
            if session.get("role") not in allowed_roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def compute_grade(total_marks):
    """Return (letter_grade, grade_point) for a given total mark out of 100."""
    score = round(max(0.0, min(100.0, float(total_marks))), 2)
    for threshold, letter, gp in Config.GRADING_SCALE:
        if score >= threshold:
            return letter, gp
    return "F", 0.00


def compute_fee_status(amount_due, amount_paid, due_date_str):
    """Determine invoice status from due/paid amounts and due date."""
    from datetime import date

    due = float(amount_due)
    paid = float(amount_paid)
    if due > 0 and paid >= due:
        return "Paid"
    if paid > 0:
        return "Partial"
    if due_date_str and due_date_str < date.today().isoformat():
        return "Overdue"
    return "Unpaid"


def calculate_student_cgpa(db, student_id):
    """Calculate weighted CGPA, total credits earned, and term-wise GPA."""
    rows = db.execute(
        """
        SELECT e.term, c.code, c.title, c.credits,
               g.attendance_marks, g.assignment_marks, g.midterm_marks, g.final_marks,
               g.total_marks, g.letter_grade, g.grade_point
        FROM enrollments e
        JOIN courses c ON c.id = e.course_id
        LEFT JOIN grades g ON g.enrollment_id = e.id
        WHERE e.student_id = ?
        ORDER BY e.term DESC, c.code ASC
        """,
        (student_id,),
    ).fetchall()

    total_quality_points = 0.0
    total_graded_credits = 0.0
    earned_credits = 0.0
    term_buckets = {}

    for r in rows:
        term = r["term"]
        term_buckets.setdefault(term, {"quality": 0.0, "credits": 0.0, "courses": []})
        term_buckets[term]["courses"].append(r)

        if r["letter_grade"] is not None:
            credits = float(r["credits"])
            gp = float(r["grade_point"])
            total_quality_points += gp * credits
            total_graded_credits += credits
            term_buckets[term]["quality"] += gp * credits
            term_buckets[term]["credits"] += credits
            if gp > 0:
                earned_credits += credits

    cgpa = round(total_quality_points / total_graded_credits, 2) if total_graded_credits > 0 else 0.00

    terms = []
    for term, bucket in term_buckets.items():
        term_gpa = round(bucket["quality"] / bucket["credits"], 2) if bucket["credits"] > 0 else 0.00
        terms.append({
            "term": term,
            "gpa": term_gpa,
            "credits": bucket["credits"],
            "courses": bucket["courses"],
        })

    return {
        "cgpa": cgpa,
        "graded_credits": total_graded_credits,
        "earned_credits": earned_credits,
        "terms": terms,
        "rows": rows,
    }


def calculate_student_attendance(db, student_id):
    """Return overall and per-course attendance stats for a student."""
    rows = db.execute(
        """
        SELECT c.id AS course_id, c.code, c.title, e.term,
               COUNT(a.id) AS total_classes,
               SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present_count,
               SUM(CASE WHEN a.status = 'Late' THEN 1 ELSE 0 END) AS late_count,
               SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent_count
        FROM enrollments e
        JOIN courses c ON c.id = e.course_id
        LEFT JOIN attendance a ON a.enrollment_id = e.id
        WHERE e.student_id = ?
        GROUP BY e.id
        ORDER BY e.term DESC, c.code ASC
        """,
        (student_id,),
    ).fetchall()

    total_all = 0
    attended_all = 0
    courses = []
    for r in rows:
        tot = r["total_classes"] or 0
        pres = r["present_count"] or 0
        late = r["late_count"] or 0
        abse = r["absent_count"] or 0
        pct = round(((pres + late) / tot) * 100, 1) if tot > 0 else 0.0
        total_all += tot
        attended_all += pres + late
        courses.append({
            "course_id": r["course_id"],
            "code": r["code"],
            "title": r["title"],
            "term": r["term"],
            "total": tot,
            "present": pres,
            "late": late,
            "absent": abse,
            "percentage": pct,
        })

    overall_pct = round((attended_all / total_all) * 100, 1) if total_all > 0 else 0.0
    return {"overall_pct": overall_pct, "total_classes": total_all, "attended": attended_all, "courses": courses}


def get_current_teacher(db):
    """Return the teacher row linked to the logged-in user, or None."""
    if session.get("role") != "teacher":
        return None
    return db.execute("SELECT * FROM teachers WHERE user_id = ?", (session["user_id"],)).fetchone()


def get_current_student(db):
    """Return the student row linked to the logged-in user, or None."""
    if session.get("role") != "student":
        return None
    return db.execute("SELECT * FROM students WHERE user_id = ?", (session["user_id"],)).fetchone()


def teacher_owns_course(db, course_id):
    """Return True if the logged-in user is admin or the teacher assigned to course_id."""
    if session.get("role") == "admin":
        return True
    teacher = get_current_teacher(db)
    if not teacher:
        return False
    course = db.execute("SELECT teacher_id FROM courses WHERE id = ?", (course_id,)).fetchone()
    return bool(course and course["teacher_id"] == teacher["id"])


def teacher_teaches_student(db, student_id):
    """Return True if the logged-in teacher has this student in at least one assigned course."""
    teacher = get_current_teacher(db)
    if not teacher:
        return False
    row = db.execute(
        """
        SELECT 1 FROM enrollments e
        JOIN courses c ON c.id = e.course_id
        WHERE e.student_id = ? AND c.teacher_id = ?
        LIMIT 1
        """,
        (student_id, teacher["id"]),
    ).fetchone()
    return row is not None


def make_csv_response(filename, headers, rows):
    """Build a downloadable CSV HTTP response."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return Response(
        buf.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def log_activity(db, action, details="", user_id=None, actor_name=None, actor_role=None):
    """Record a real-time audit log entry in SQLite."""
    uid = user_id if user_id is not None else session.get("user_id")
    name = actor_name or session.get("full_name") or "System"
    role = actor_role or session.get("role") or "system"
    db.execute(
        "INSERT INTO activity_logs (user_id, actor_name, actor_role, action, details) VALUES (?, ?, ?, ?, ?)",
        (uid, name, role, action, details),
    )


def get_setting(db, key, default=""):
    """Read a configurable portal setting from SQLite."""
    row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(db, key, value):
    """Insert or update a configurable portal setting."""
    db.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def has_any_users(db):
    """Return True if at least one user account exists."""
    return db.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0


def ensure_default_departments(db, departments):
    """Insert base departments if the departments table is empty."""
    count = db.execute("SELECT COUNT(*) FROM departments").fetchone()[0]
    if count == 0:
        for code, name in departments:
            db.execute(
                "INSERT OR IGNORE INTO departments (code, name) VALUES (?, ?)",
                (code, name),
            )
        db.commit()
