"""Student Management System — Main Flask Application (Real-Time Edition).

Full-stack academic management app featuring:
- First-run real Admin setup wizard (no hardcoded demo accounts)
- Real Student self-registration (/register)
- Role-based authentication & access control (Admin, Teacher, Student)
- Student CRUD + search/filter/CSV export
- Teacher directory & CRUD (Admin)
- Course catalog, teacher assignment & enrollment management
- Bulk attendance marking & course/student reports
- Grade entry (4.00 UGC grading scale) & printable transcripts/CGPA
- Fee invoicing, payment recording & printable receipts
- Live dashboard polling API (/api/live/stats) & real-time activity feed
- Admin portal settings & department management (/settings)
"""
import os
import sqlite3
from datetime import date, datetime
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from database import get_db, init_app, init_db
from utils import (
    calculate_student_attendance,
    calculate_student_cgpa,
    compute_fee_status,
    compute_grade,
    ensure_default_departments,
    get_csrf_token,
    get_current_student,
    get_current_teacher,
    get_setting,
    has_any_users,
    log_activity,
    login_required,
    make_csv_response,
    role_required,
    set_setting,
    teacher_owns_course,
    teacher_teaches_student,
    verify_csrf,
)


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    init_app(app)

    # Ensure database schema and base departments exist on startup (no demo accounts!)
    with app.app_context():
        os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
        init_db()
        ensure_default_departments(get_db(), app.config["DEFAULT_DEPARTMENTS"])

    def current_term_val():
        db = get_db()
        return get_setting(db, "current_term", app.config["CURRENT_TERM"])

    # Inject shared context into every Jinja template
    @app.context_processor
    def inject_globals():
        db = get_db()
        return {
            "app_name": get_setting(db, "portal_name", app.config["APP_NAME"]),
            "institution_name": get_setting(db, "institution_name", app.config["INSTITUTION_NAME"]),
            "current_term": get_setting(db, "current_term", app.config["CURRENT_TERM"]),
            "currency": get_setting(db, "currency_symbol", app.config["CURRENCY_SYMBOL"]),
            "csrf_token": get_csrf_token,
            "current_user": {
                "id": session.get("user_id"),
                "username": session.get("username"),
                "full_name": session.get("full_name"),
                "role": session.get("role"),
            },
            "today_iso": date.today().isoformat(),
            "grading_scale": app.config["GRADING_SCALE"],
            "has_users": has_any_users(db),
        }

    # Global CSRF verification for all POST requests
    @app.before_request
    def check_csrf():
        if request.method == "POST":
            verify_csrf()

    # ------------------------------------------------------------------
    # Error Handlers
    # ------------------------------------------------------------------
    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/403.html", message=getattr(e, "description", None)), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/404.html"), 404

    # ------------------------------------------------------------------
    # Authentication & Role-Based Account Creation
    # ------------------------------------------------------------------
    @app.route("/")
    def index():
        if "user_id" in session:
            return redirect(url_for("dashboard"))
        return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if "user_id" in session:
            return redirect(url_for("dashboard"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")

            if not username or not password:
                flash("Please enter both username and password.", "danger")
                return render_template("login.html", username=username)

            db = get_db()
            user = db.execute("SELECT * FROM users WHERE username = ? OR email = ?", (username, username.lower())).fetchone()
            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                session["full_name"] = user["full_name"]
                session["role"] = user["role"]
                get_csrf_token()
                log_activity(db, "User Signed In", f"{user['username']} ({user['role']}) signed in.")
                db.commit()
                flash(f"Welcome back, {user['full_name']}!", "success")

                next_url = request.args.get("next")
                if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                    return redirect(next_url)
                return redirect(url_for("dashboard"))

            flash("Invalid username or password.", "danger")
            return render_template("login.html", username=username)

        return render_template("login.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        db = get_db()
        if "user_id" in session:
            return redirect(url_for("dashboard"))

        departments = db.execute("SELECT * FROM departments ORDER BY code ASC").fetchall()

        if request.method == "POST":
            role = request.form.get("role", "student").strip().lower()
            if role not in ("student", "teacher", "admin"):
                flash("Please select a valid account role.", "danger")
                return render_template("register.html", form=request.form, departments=departments)

            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            phone = request.form.get("phone", "").strip()
            username = request.form.get("username", "").strip().lower()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not full_name or not email or not username:
                flash("Full Name, Email, and Username are required.", "danger")
                return render_template("register.html", form=request.form, departments=departments)
            if len(password) < 6:
                flash("Password must be at least 6 characters.", "danger")
                return render_template("register.html", form=request.form, departments=departments)
            if password != confirm_password:
                flash("Passwords do not match.", "danger")
                return render_template("register.html", form=request.form, departments=departments)

            if role == "student":
                student_id_code = request.form.get("student_id", "").strip().upper()
                if not student_id_code:
                    flash("Student ID is required for a Student account.", "danger")
                    return render_template("register.html", form=request.form, departments=departments)
                gender = request.form.get("gender", "Male")
                department_id = request.form.get("department_id") or None
                semester = int(request.form.get("semester") or 1)
                batch = request.form.get("batch", "").strip() or str(date.today().year)

                try:
                    u_cur = db.execute(
                        "INSERT INTO users (username, password_hash, role, full_name, email) VALUES (?, ?, 'student', ?, ?)",
                        (username, generate_password_hash(password), full_name, email),
                    )
                    db.execute(
                        """INSERT INTO students
                           (user_id, student_id, full_name, email, phone, gender, department_id, semester, batch, status)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active')""",
                        (u_cur.lastrowid, student_id_code, full_name, email, phone, gender, department_id, semester, batch),
                    )
                    log_activity(
                        db,
                        "Student Registered",
                        f"{full_name} ({student_id_code}) created an account.",
                        user_id=u_cur.lastrowid,
                        actor_name=full_name,
                        actor_role="student",
                    )
                    db.commit()
                    user_id = u_cur.lastrowid
                except sqlite3.IntegrityError:
                    db.rollback()
                    flash("Student ID, Username, or Email is already registered.", "danger")
                    return render_template("register.html", form=request.form, departments=departments)

            elif role == "teacher":
                employee_id = request.form.get("employee_id", "").strip().upper()
                if not employee_id:
                    flash("Employee ID is required for a Teacher account.", "danger")
                    return render_template("register.html", form=request.form, departments=departments)
                department_id = request.form.get("department_id") or None
                designation = request.form.get("designation", "Lecturer").strip() or "Lecturer"

                try:
                    u_cur = db.execute(
                        "INSERT INTO users (username, password_hash, role, full_name, email) VALUES (?, ?, 'teacher', ?, ?)",
                        (username, generate_password_hash(password), full_name, email),
                    )
                    db.execute(
                        """INSERT INTO teachers
                           (user_id, employee_id, full_name, email, phone, department_id, designation)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (u_cur.lastrowid, employee_id, full_name, email, phone, department_id, designation),
                    )
                    log_activity(
                        db,
                        "Teacher Registered",
                        f"{full_name} ({employee_id}) created an account.",
                        user_id=u_cur.lastrowid,
                        actor_name=full_name,
                        actor_role="teacher",
                    )
                    db.commit()
                    user_id = u_cur.lastrowid
                except sqlite3.IntegrityError:
                    db.rollback()
                    flash("Employee ID, Username, or Email is already registered.", "danger")
                    return render_template("register.html", form=request.form, departments=departments)

            else:  # admin
                try:
                    u_cur = db.execute(
                        "INSERT INTO users (username, password_hash, role, full_name, email) VALUES (?, ?, 'admin', ?, ?)",
                        (username, generate_password_hash(password), full_name, email),
                    )
                    log_activity(
                        db,
                        "Admin Registered",
                        f"{full_name} ({username}) created an admin account.",
                        user_id=u_cur.lastrowid,
                        actor_name=full_name,
                        actor_role="admin",
                    )
                    db.commit()
                    user_id = u_cur.lastrowid
                except sqlite3.IntegrityError:
                    db.rollback()
                    flash("Username or Email is already registered.", "danger")
                    return render_template("register.html", form=request.form, departments=departments)

            session.clear()
            session["user_id"] = user_id
            session["username"] = username
            session["full_name"] = full_name
            session["role"] = role
            get_csrf_token()
            flash(f"{role.title()} account created successfully! Welcome aboard.", "success")
            return redirect(url_for("dashboard"))

        return render_template("register.html", form={"role": "student"}, departments=departments)

    @app.route("/logout")
    def logout():
        session.clear()
        flash("You have been logged out safely.", "info")
        return redirect(url_for("login"))

    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
        linked_student = get_current_student(db)
        linked_teacher = get_current_teacher(db)

        if request.method == "POST":
            current_pw = request.form.get("current_password", "")
            new_pw = request.form.get("new_password", "")
            confirm_pw = request.form.get("confirm_password", "")

            if not check_password_hash(user["password_hash"], current_pw):
                flash("Current password is incorrect.", "danger")
            elif len(new_pw) < 6:
                flash("New password must be at least 6 characters.", "danger")
            elif new_pw != confirm_pw:
                flash("New password and confirmation do not match.", "danger")
            else:
                db.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (generate_password_hash(new_pw), user["id"]),
                )
                log_activity(db, "Password Changed", f"{user['username']} updated their password.")
                db.commit()
                flash("Password updated successfully.", "success")
                return redirect(url_for("profile"))

        return render_template(
            "profile.html",
            user=user,
            student=linked_student,
            teacher=linked_teacher,
        )

    # ------------------------------------------------------------------
    # Admin Settings & Departments Management
    # ------------------------------------------------------------------
    @app.route("/settings", methods=["GET", "POST"])
    @role_required("admin")
    def settings():
        db = get_db()
        if request.method == "POST":
            action = request.form.get("action", "general")
            if action == "general":
                set_setting(db, "portal_name", request.form.get("portal_name", "").strip() or "Student Portal")
                set_setting(db, "institution_name", request.form.get("institution_name", "").strip())
                set_setting(db, "current_term", request.form.get("current_term", "").strip() or app.config["CURRENT_TERM"])
                set_setting(db, "currency_symbol", request.form.get("currency_symbol", "").strip() or "৳")
                log_activity(db, "Settings Updated", "Portal configuration updated.")
                db.commit()
                flash("Settings saved successfully.", "success")
            elif action == "add_department":
                code = request.form.get("dept_code", "").strip().upper()
                name = request.form.get("dept_name", "").strip()
                if not code or not name:
                    flash("Department code and name are required.", "danger")
                else:
                    try:
                        db.execute("INSERT INTO departments (code, name) VALUES (?, ?)", (code, name))
                        log_activity(db, "Department Added", f"{code} — {name}")
                        db.commit()
                        flash(f"Department {code} added.", "success")
                    except sqlite3.IntegrityError:
                        flash("A department with that code already exists.", "warning")
            elif action == "delete_department":
                dept_id = request.form.get("dept_id", type=int)
                if dept_id:
                    dept = db.execute("SELECT code FROM departments WHERE id = ?", (dept_id,)).fetchone()
                    if dept:
                        db.execute("DELETE FROM departments WHERE id = ?", (dept_id,))
                        log_activity(db, "Department Removed", f"{dept['code']}")
                        db.commit()
                        flash(f"Department {dept['code']} removed.", "info")
            return redirect(url_for("settings"))

        departments = db.execute(
            """SELECT d.*,
                      (SELECT COUNT(*) FROM students s WHERE s.department_id = d.id) AS student_count,
                      (SELECT COUNT(*) FROM courses c WHERE c.department_id = d.id) AS course_count
               FROM departments d ORDER BY d.code ASC"""
        ).fetchall()
        return render_template("settings.html", departments=departments)

    # ------------------------------------------------------------------
    # Real-Time Live Stats JSON API (for Dashboard Auto-Refresh)
    # ------------------------------------------------------------------
    @app.route("/api/live/stats")
    @login_required
    def api_live_stats():
        db = get_db()
        role = session.get("role")
        now_str = datetime.now().strftime("%H:%M:%S")

        if role == "admin":
            total_students = db.execute("SELECT COUNT(*) FROM students").fetchone()[0]
            active_students = db.execute("SELECT COUNT(*) FROM students WHERE status = 'Active'").fetchone()[0]
            total_teachers = db.execute("SELECT COUNT(*) FROM teachers").fetchone()[0]
            total_courses = db.execute("SELECT COUNT(*) FROM courses").fetchone()[0]
            att_row = db.execute(
                """SELECT COUNT(*) AS total,
                          SUM(CASE WHEN status IN ('Present','Late') THEN 1 ELSE 0 END) AS attended
                   FROM attendance"""
            ).fetchone()
            avg_att = round((att_row["attended"] / att_row["total"]) * 100, 1) if att_row["total"] else 0.0
            fee_row = db.execute(
                """SELECT COALESCE(SUM(amount_due), 0) AS due,
                          COALESCE(SUM(amount_paid), 0) AS paid
                   FROM fees"""
            ).fetchone()
            logs = db.execute(
                "SELECT actor_name, actor_role, action, details, created_at FROM activity_logs ORDER BY id DESC LIMIT 10"
            ).fetchall()
            return jsonify({
                "role": "admin",
                "server_time": now_str,
                "total_students": total_students,
                "active_students": active_students,
                "total_teachers": total_teachers,
                "total_courses": total_courses,
                "avg_attendance": avg_att,
                "pending_fees": round(max(0.0, fee_row["due"] - fee_row["paid"]), 2),
                "collected_fees": round(fee_row["paid"], 2),
                "currency": get_setting(db, "currency_symbol", app.config["CURRENCY_SYMBOL"]),
                "logs": [dict(l) for l in logs],
            })

        if role == "teacher":
            teacher = get_current_teacher(db)
            if not teacher:
                return jsonify({"role": "teacher", "server_time": now_str, "course_count": 0, "student_count": 0, "graded_count": 0, "avg_attendance": 0.0})
            course_count = db.execute("SELECT COUNT(*) FROM courses WHERE teacher_id = ?", (teacher["id"],)).fetchone()[0]
            student_count = db.execute(
                "SELECT COUNT(DISTINCT e.student_id) FROM enrollments e JOIN courses c ON c.id = e.course_id WHERE c.teacher_id = ?",
                (teacher["id"],),
            ).fetchone()[0]
            graded_count = db.execute(
                "SELECT COUNT(*) FROM grades g JOIN enrollments e ON e.id = g.enrollment_id JOIN courses c ON c.id = e.course_id WHERE c.teacher_id = ?",
                (teacher["id"],),
            ).fetchone()[0]
            att_row = db.execute(
                """SELECT COUNT(*) AS total,
                          SUM(CASE WHEN a.status IN ('Present','Late') THEN 1 ELSE 0 END) AS attended
                   FROM attendance a
                   JOIN enrollments e ON e.id = a.enrollment_id
                   JOIN courses c ON c.id = e.course_id
                   WHERE c.teacher_id = ?""",
                (teacher["id"],),
            ).fetchone()
            avg_att = round((att_row["attended"] / att_row["total"]) * 100, 1) if att_row["total"] else 0.0
            return jsonify({
                "role": "teacher",
                "server_time": now_str,
                "course_count": course_count,
                "student_count": student_count,
                "graded_count": graded_count,
                "avg_attendance": avg_att,
            })

        # student
        student = get_current_student(db)
        if not student:
            return jsonify({"role": "student", "server_time": now_str})
        cgpa_data = calculate_student_cgpa(db, student["id"])
        att_data = calculate_student_attendance(db, student["id"])
        fee_row = db.execute(
            "SELECT COALESCE(SUM(amount_due), 0) AS due, COALESCE(SUM(amount_paid), 0) AS paid FROM fees WHERE student_id = ?",
            (student["id"],),
        ).fetchone()
        return jsonify({
            "role": "student",
            "server_time": now_str,
            "cgpa": cgpa_data["cgpa"],
            "earned_credits": cgpa_data["earned_credits"],
            "attendance_pct": att_data["overall_pct"],
            "pending_fees": round(max(0.0, fee_row["due"] - fee_row["paid"]), 2),
            "currency": get_setting(db, "currency_symbol", app.config["CURRENCY_SYMBOL"]),
        })

    # ------------------------------------------------------------------
    # Dashboard (Role-Aware)
    # ------------------------------------------------------------------
    @app.route("/dashboard")
    @login_required
    def dashboard():
        db = get_db()
        role = session.get("role")

        if role == "admin":
            total_students = db.execute("SELECT COUNT(*) FROM students").fetchone()[0]
            active_students = db.execute("SELECT COUNT(*) FROM students WHERE status = 'Active'").fetchone()[0]
            total_teachers = db.execute("SELECT COUNT(*) FROM teachers").fetchone()[0]
            total_courses = db.execute("SELECT COUNT(*) FROM courses").fetchone()[0]

            att_row = db.execute(
                """SELECT COUNT(*) AS total,
                          SUM(CASE WHEN status IN ('Present','Late') THEN 1 ELSE 0 END) AS attended
                   FROM attendance"""
            ).fetchone()
            avg_attendance = round((att_row["attended"] / att_row["total"]) * 100, 1) if att_row["total"] else 0.0

            fee_row = db.execute(
                """SELECT COALESCE(SUM(amount_due), 0) AS due,
                          COALESCE(SUM(amount_paid), 0) AS paid
                   FROM fees"""
            ).fetchone()
            pending_fees = round(max(0.0, fee_row["due"] - fee_row["paid"]), 2)
            collected_fees = round(fee_row["paid"], 2)

            dept_stats = db.execute(
                """SELECT d.code, d.name, COUNT(s.id) AS student_count
                   FROM departments d
                   LEFT JOIN students s ON s.department_id = d.id
                   GROUP BY d.id
                   ORDER BY student_count DESC, d.code ASC"""
            ).fetchall()

            grade_dist = db.execute(
                """SELECT letter_grade, COUNT(*) AS count
                   FROM grades
                   GROUP BY letter_grade"""
            ).fetchall()
            grade_map = {r["letter_grade"]: r["count"] for r in grade_dist}
            ordered_grades = [
                {"grade": g, "count": grade_map.get(g, 0)}
                for g in ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "D", "F"]
            ]

            recent_students = db.execute(
                """SELECT s.*, d.code AS dept_code
                   FROM students s
                   LEFT JOIN departments d ON d.id = s.department_id
                   ORDER BY s.id DESC LIMIT 6"""
            ).fetchall()

            overdue_invoices = db.execute(
                """SELECT f.*, s.full_name AS student_name, s.student_id AS roll_no
                   FROM fees f
                   JOIN students s ON s.id = f.student_id
                   WHERE f.status IN ('Overdue', 'Unpaid', 'Partial')
                   ORDER BY f.due_date ASC LIMIT 5"""
            ).fetchall()

            recent_logs = db.execute(
                "SELECT * FROM activity_logs ORDER BY id DESC LIMIT 10"
            ).fetchall()

            return render_template(
                "dashboard.html",
                mode="admin",
                stats={
                    "total_students": total_students,
                    "active_students": active_students,
                    "total_teachers": total_teachers,
                    "total_courses": total_courses,
                    "avg_attendance": avg_attendance,
                    "pending_fees": pending_fees,
                    "collected_fees": collected_fees,
                    "total_fees_due": fee_row["due"],
                },
                dept_stats=dept_stats,
                grade_dist=ordered_grades,
                recent_students=recent_students,
                overdue_invoices=overdue_invoices,
                recent_logs=recent_logs,
            )

        if role == "teacher":
            teacher = get_current_teacher(db)
            if not teacher:
                flash("Your teacher profile is not linked yet. Contact Admin.", "warning")
                return render_template("dashboard.html", mode="teacher", teacher=None, courses=[], stats={})

            courses = db.execute(
                """SELECT c.*, d.code AS dept_code,
                          COUNT(DISTINCT e.student_id) AS student_count,
                          (SELECT COUNT(*) FROM attendance a
                           JOIN enrollments e2 ON e2.id = a.enrollment_id
                           WHERE e2.course_id = c.id) AS att_records,
                          (SELECT SUM(CASE WHEN a.status IN ('Present','Late') THEN 1 ELSE 0 END)
                           FROM attendance a
                           JOIN enrollments e2 ON e2.id = a.enrollment_id
                           WHERE e2.course_id = c.id) AS att_present
                   FROM courses c
                   LEFT JOIN departments d ON d.id = c.department_id
                   LEFT JOIN enrollments e ON e.course_id = c.id
                   WHERE c.teacher_id = ?
                   GROUP BY c.id
                   ORDER BY c.code ASC""",
                (teacher["id"],),
            ).fetchall()

            unique_students = db.execute(
                """SELECT COUNT(DISTINCT e.student_id)
                   FROM enrollments e
                   JOIN courses c ON c.id = e.course_id
                   WHERE c.teacher_id = ?""",
                (teacher["id"],),
            ).fetchone()[0]

            graded_count = db.execute(
                """SELECT COUNT(*)
                   FROM grades g
                   JOIN enrollments e ON e.id = g.enrollment_id
                   JOIN courses c ON c.id = e.course_id
                   WHERE c.teacher_id = ?""",
                (teacher["id"],),
            ).fetchone()[0]

            total_att = sum((c["att_records"] or 0) for c in courses)
            pres_att = sum((c["att_present"] or 0) for c in courses)
            avg_att = round((pres_att / total_att) * 100, 1) if total_att > 0 else 0.0

            return render_template(
                "dashboard.html",
                mode="teacher",
                teacher=teacher,
                courses=courses,
                stats={
                    "course_count": len(courses),
                    "student_count": unique_students,
                    "graded_count": graded_count,
                    "avg_attendance": avg_att,
                },
            )

        # Student dashboard
        student = get_current_student(db)
        if not student:
            flash("Your student profile is not linked yet. Contact Admin.", "warning")
            return render_template("dashboard.html", mode="student", student=None)

        dept = db.execute("SELECT * FROM departments WHERE id = ?", (student["department_id"],)).fetchone()
        cgpa_data = calculate_student_cgpa(db, student["id"])
        att_data = calculate_student_attendance(db, student["id"])

        fee_row = db.execute(
            """SELECT COALESCE(SUM(amount_due), 0) AS due,
                      COALESCE(SUM(amount_paid), 0) AS paid
               FROM fees WHERE student_id = ?""",
            (student["id"],),
        ).fetchone()
        pending_fees = round(max(0.0, fee_row["due"] - fee_row["paid"]), 2)

        recent_fees = db.execute(
            "SELECT * FROM fees WHERE student_id = ? ORDER BY due_date DESC LIMIT 5",
            (student["id"],),
        ).fetchall()

        return render_template(
            "dashboard.html",
            mode="student",
            student=student,
            dept=dept,
            cgpa_data=cgpa_data,
            att_data=att_data,
            pending_fees=pending_fees,
            recent_fees=recent_fees,
        )

    # ------------------------------------------------------------------
    # Students CRUD + Search / Filter / CSV Export
    # ------------------------------------------------------------------
    @app.route("/students")
    @role_required("admin", "teacher")
    def students_list():
        db = get_db()
        q = request.args.get("q", "").strip()
        dept_id = request.args.get("department_id", "").strip()
        semester = request.args.get("semester", "").strip()
        status = request.args.get("status", "").strip()

        sql = """
            SELECT s.*, d.code AS dept_code, d.name AS dept_name,
                   (SELECT ROUND(SUM(g.grade_point * c.credits) / NULLIF(SUM(c.credits), 0), 2)
                    FROM enrollments e
                    JOIN courses c ON c.id = e.course_id
                    JOIN grades g ON g.enrollment_id = e.id
                    WHERE e.student_id = s.id) AS cgpa
            FROM students s
            LEFT JOIN departments d ON d.id = s.department_id
            WHERE 1 = 1
        """
        params = []

        if session.get("role") == "teacher":
            teacher = get_current_teacher(db)
            if teacher:
                sql += """ AND s.id IN (
                    SELECT e.student_id FROM enrollments e
                    JOIN courses c ON c.id = e.course_id
                    WHERE c.teacher_id = ?
                )"""
                params.append(teacher["id"])
            else:
                sql += " AND 1 = 0"

        if q:
            like = f"%{q}%"
            sql += " AND (s.full_name LIKE ? OR s.student_id LIKE ? OR s.email LIKE ?)"
            params.extend([like, like, like])
        if dept_id:
            sql += " AND s.department_id = ?"
            params.append(dept_id)
        if semester:
            sql += " AND s.semester = ?"
            params.append(semester)
        if status:
            sql += " AND s.status = ?"
            params.append(status)

        sql += " ORDER BY s.student_id ASC"
        students = db.execute(sql, params).fetchall()
        departments = db.execute("SELECT * FROM departments ORDER BY code ASC").fetchall()

        return render_template(
            "students/list.html",
            students=students,
            departments=departments,
            filters={"q": q, "department_id": dept_id, "semester": semester, "status": status},
        )

    @app.route("/students/export")
    @role_required("admin")
    def students_export():
        db = get_db()
        rows = db.execute(
            """SELECT s.student_id, s.full_name, s.email, s.phone, s.gender,
                      d.code AS dept_code, s.semester, s.batch, s.status, s.enrolled_date
               FROM students s
               LEFT JOIN departments d ON d.id = s.department_id
               ORDER BY s.student_id ASC"""
        ).fetchall()
        headers = ["Student ID", "Full Name", "Email", "Phone", "Gender", "Department", "Semester", "Batch", "Status", "Enrolled Date"]
        data = [[r[h_col] for h_col in range(len(headers))] for r in rows]
        return make_csv_response("students_export.csv", headers, data)

    @app.route("/students/new", methods=["GET", "POST"])
    @role_required("admin")
    def student_new():
        db = get_db()
        departments = db.execute("SELECT * FROM departments ORDER BY code ASC").fetchall()

        if request.method == "POST":
            student_id_code = request.form.get("student_id", "").strip().upper()
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            phone = request.form.get("phone", "").strip()
            gender = request.form.get("gender", "Male")
            dob = request.form.get("date_of_birth", "").strip() or None
            address = request.form.get("address", "").strip()
            department_id = request.form.get("department_id") or None
            semester = int(request.form.get("semester") or 1)
            batch = request.form.get("batch", "").strip() or str(date.today().year)
            status = request.form.get("status", "Active")
            create_login = request.form.get("create_login") == "1"
            login_password = request.form.get("login_password", "").strip() or "student123"

            if not student_id_code or not full_name or not email:
                flash("Student ID, Full Name, and Email are required.", "danger")
                return render_template("students/form.html", student=request.form, departments=departments, is_edit=False)

            try:
                user_id = None
                if create_login:
                    username = student_id_code.lower()
                    u_cur = db.execute(
                        "INSERT INTO users (username, password_hash, role, full_name, email) VALUES (?, ?, 'student', ?, ?)",
                        (username, generate_password_hash(login_password), full_name, email),
                    )
                    user_id = u_cur.lastrowid

                cur = db.execute(
                    """INSERT INTO students
                       (user_id, student_id, full_name, email, phone, gender, date_of_birth, address, department_id, semester, batch, status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (user_id, student_id_code, full_name, email, phone, gender, dob, address, department_id, semester, batch, status),
                )
                log_activity(db, "Student Added", f"{full_name} ({student_id_code})")
                db.commit()
                msg = f"Student {full_name} ({student_id_code}) added successfully."
                if create_login:
                    msg += f" Portal login: {student_id_code.lower()}"
                flash(msg, "success")
                return redirect(url_for("student_detail", id=cur.lastrowid))
            except sqlite3.IntegrityError:
                db.rollback()
                flash("A student with that Student ID or Email already exists.", "danger")
                return render_template("students/form.html", student=request.form, departments=departments, is_edit=False)

        return render_template("students/form.html", student=None, departments=departments, is_edit=False)

    @app.route("/students/<int:id>")
    @login_required
    def student_detail(id):
        db = get_db()
        role = session.get("role")
        if role == "student":
            me = get_current_student(db)
            if not me or me["id"] != id:
                abort(403)
        elif role == "teacher":
            if not teacher_teaches_student(db, id):
                abort(403)

        student = db.execute(
            """SELECT s.*, d.code AS dept_code, d.name AS dept_name, u.username
               FROM students s
               LEFT JOIN departments d ON d.id = s.department_id
               LEFT JOIN users u ON u.id = s.user_id
               WHERE s.id = ?""",
            (id,),
        ).fetchone()
        if not student:
            abort(404)

        cgpa_data = calculate_student_cgpa(db, id)
        att_data = calculate_student_attendance(db, id)

        enrolled_courses = db.execute(
            """SELECT e.id AS enrollment_id, e.term, c.id AS course_id, c.code, c.title, c.credits,
                      t.full_name AS teacher_name, g.total_marks, g.letter_grade, g.grade_point
               FROM enrollments e
               JOIN courses c ON c.id = e.course_id
               LEFT JOIN teachers t ON t.id = c.teacher_id
               LEFT JOIN grades g ON g.enrollment_id = e.id
               WHERE e.student_id = ?
               ORDER BY e.term DESC, c.code ASC""",
            (id,),
        ).fetchall()

        fees = db.execute(
            "SELECT * FROM fees WHERE student_id = ? ORDER BY due_date DESC",
            (id,),
        ).fetchall()
        total_due = sum(float(f["amount_due"]) for f in fees)
        total_paid = sum(float(f["amount_paid"]) for f in fees)

        all_courses = db.execute("SELECT id, code, title, credits FROM courses ORDER BY code ASC").fetchall()

        return render_template(
            "students/detail.html",
            student=student,
            cgpa_data=cgpa_data,
            att_data=att_data,
            enrolled_courses=enrolled_courses,
            fees=fees,
            fee_summary={"due": total_due, "paid": total_paid, "balance": max(0.0, total_due - total_paid)},
            all_courses=all_courses,
        )

    @app.route("/students/<int:id>/edit", methods=["GET", "POST"])
    @role_required("admin")
    def student_edit(id):
        db = get_db()
        student = db.execute("SELECT * FROM students WHERE id = ?", (id,)).fetchone()
        if not student:
            abort(404)
        departments = db.execute("SELECT * FROM departments ORDER BY code ASC").fetchall()

        if request.method == "POST":
            student_id_code = request.form.get("student_id", "").strip().upper()
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            phone = request.form.get("phone", "").strip()
            gender = request.form.get("gender", "Male")
            dob = request.form.get("date_of_birth", "").strip() or None
            address = request.form.get("address", "").strip()
            department_id = request.form.get("department_id") or None
            semester = int(request.form.get("semester") or 1)
            batch = request.form.get("batch", "").strip()
            status = request.form.get("status", "Active")

            if not student_id_code or not full_name or not email:
                flash("Student ID, Full Name, and Email are required.", "danger")
                return render_template("students/form.html", student=request.form, departments=departments, is_edit=True, student_pk=id)

            try:
                db.execute(
                    """UPDATE students
                       SET student_id=?, full_name=?, email=?, phone=?, gender=?, date_of_birth=?,
                           address=?, department_id=?, semester=?, batch=?, status=?
                       WHERE id=?""",
                    (student_id_code, full_name, email, phone, gender, dob, address, department_id, semester, batch, status, id),
                )
                if student["user_id"]:
                    db.execute(
                        "UPDATE users SET full_name=?, email=? WHERE id=?",
                        (full_name, email, student["user_id"]),
                    )
                log_activity(db, "Student Updated", f"{full_name} ({student_id_code})")
                db.commit()
                flash("Student record updated successfully.", "success")
                return redirect(url_for("student_detail", id=id))
            except sqlite3.IntegrityError:
                db.rollback()
                flash("Student ID or Email is already in use by another record.", "danger")

        return render_template("students/form.html", student=student, departments=departments, is_edit=True, student_pk=id)

    @app.route("/students/<int:id>/delete", methods=["POST"])
    @role_required("admin")
    def student_delete(id):
        db = get_db()
        student = db.execute("SELECT * FROM students WHERE id = ?", (id,)).fetchone()
        if not student:
            abort(404)
        db.execute("DELETE FROM students WHERE id = ?", (id,))
        if student["user_id"]:
            db.execute("DELETE FROM users WHERE id = ?", (student["user_id"],))
        log_activity(db, "Student Deleted", f"{student['full_name']} ({student['student_id']})")
        db.commit()
        flash(f"Student {student['full_name']} deleted.", "info")
        return redirect(url_for("students_list"))

    # ------------------------------------------------------------------
    # Teachers CRUD (Admin Only)
    # ------------------------------------------------------------------
    @app.route("/teachers")
    @role_required("admin")
    def teachers_list():
        db = get_db()
        teachers = db.execute(
            """SELECT t.*, d.code AS dept_code, d.name AS dept_name, u.username,
                      COUNT(c.id) AS course_count
               FROM teachers t
               LEFT JOIN departments d ON d.id = t.department_id
               LEFT JOIN users u ON u.id = t.user_id
               LEFT JOIN courses c ON c.teacher_id = t.id
               GROUP BY t.id
               ORDER BY t.employee_id ASC"""
        ).fetchall()
        return render_template("teachers/list.html", teachers=teachers)

    @app.route("/teachers/new", methods=["GET", "POST"])
    @role_required("admin")
    def teacher_new():
        db = get_db()
        departments = db.execute("SELECT * FROM departments ORDER BY code ASC").fetchall()

        if request.method == "POST":
            employee_id = request.form.get("employee_id", "").strip().upper()
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            phone = request.form.get("phone", "").strip()
            department_id = request.form.get("department_id") or None
            designation = request.form.get("designation", "Lecturer").strip()
            joined_date = request.form.get("joined_date", "").strip() or date.today().isoformat()
            create_login = request.form.get("create_login") == "1"
            login_password = request.form.get("login_password", "").strip() or "teacher123"

            if not employee_id or not full_name or not email:
                flash("Employee ID, Full Name, and Email are required.", "danger")
                return render_template("teachers/form.html", teacher=request.form, departments=departments, is_edit=False)

            try:
                user_id = None
                if create_login:
                    username = employee_id.lower()
                    u_cur = db.execute(
                        "INSERT INTO users (username, password_hash, role, full_name, email) VALUES (?, ?, 'teacher', ?, ?)",
                        (username, generate_password_hash(login_password), full_name, email),
                    )
                    user_id = u_cur.lastrowid
                db.execute(
                    """INSERT INTO teachers
                       (user_id, employee_id, full_name, email, phone, department_id, designation, joined_date)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (user_id, employee_id, full_name, email, phone, department_id, designation, joined_date),
                )
                log_activity(db, "Teacher Added", f"{full_name} ({employee_id})")
                db.commit()
                msg = f"Teacher {full_name} added successfully."
                if create_login:
                    msg += f" Login username: {employee_id.lower()}"
                flash(msg, "success")
                return redirect(url_for("teachers_list"))
            except sqlite3.IntegrityError:
                db.rollback()
                flash("Employee ID or Email already exists.", "danger")

        return render_template("teachers/form.html", teacher=None, departments=departments, is_edit=False)

    @app.route("/teachers/<int:id>/edit", methods=["GET", "POST"])
    @role_required("admin")
    def teacher_edit(id):
        db = get_db()
        teacher = db.execute("SELECT * FROM teachers WHERE id = ?", (id,)).fetchone()
        if not teacher:
            abort(404)
        departments = db.execute("SELECT * FROM departments ORDER BY code ASC").fetchall()

        if request.method == "POST":
            employee_id = request.form.get("employee_id", "").strip().upper()
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            phone = request.form.get("phone", "").strip()
            department_id = request.form.get("department_id") or None
            designation = request.form.get("designation", "Lecturer").strip()
            joined_date = request.form.get("joined_date", "").strip() or date.today().isoformat()

            try:
                db.execute(
                    """UPDATE teachers
                       SET employee_id=?, full_name=?, email=?, phone=?, department_id=?, designation=?, joined_date=?
                       WHERE id=?""",
                    (employee_id, full_name, email, phone, department_id, designation, joined_date, id),
                )
                if teacher["user_id"]:
                    db.execute("UPDATE users SET full_name=?, email=? WHERE id=?", (full_name, email, teacher["user_id"]))
                log_activity(db, "Teacher Updated", f"{full_name} ({employee_id})")
                db.commit()
                flash("Teacher updated successfully.", "success")
                return redirect(url_for("teachers_list"))
            except sqlite3.IntegrityError:
                db.rollback()
                flash("Employee ID or Email already in use.", "danger")

        return render_template("teachers/form.html", teacher=teacher, departments=departments, is_edit=True, teacher_pk=id)

    @app.route("/teachers/<int:id>/delete", methods=["POST"])
    @role_required("admin")
    def teacher_delete(id):
        db = get_db()
        teacher = db.execute("SELECT * FROM teachers WHERE id = ?", (id,)).fetchone()
        if not teacher:
            abort(404)
        db.execute("DELETE FROM teachers WHERE id = ?", (id,))
        if teacher["user_id"]:
            db.execute("DELETE FROM users WHERE id = ?", (teacher["user_id"],))
        log_activity(db, "Teacher Deleted", f"{teacher['full_name']} ({teacher['employee_id']})")
        db.commit()
        flash(f"Teacher {teacher['full_name']} removed.", "info")
        return redirect(url_for("teachers_list"))

    # ------------------------------------------------------------------
    # Courses & Enrollment Management
    # ------------------------------------------------------------------
    @app.route("/courses")
    @login_required
    def courses_list():
        db = get_db()
        role = session.get("role")
        dept_id = request.args.get("department_id", "").strip()
        q = request.args.get("q", "").strip()

        sql = """
            SELECT c.*, d.code AS dept_code, d.name AS dept_name, t.full_name AS teacher_name,
                   COUNT(DISTINCT e.student_id) AS enrolled_count
            FROM courses c
            LEFT JOIN departments d ON d.id = c.department_id
            LEFT JOIN teachers t ON t.id = c.teacher_id
            LEFT JOIN enrollments e ON e.course_id = c.id
            WHERE 1 = 1
        """
        params = []
        if role == "teacher":
            teacher = get_current_teacher(db)
            if teacher:
                sql += " AND c.teacher_id = ?"
                params.append(teacher["id"])
            else:
                sql += " AND 1 = 0"
        elif role == "student":
            student = get_current_student(db)
            if student:
                sql += " AND c.id IN (SELECT course_id FROM enrollments WHERE student_id = ?)"
                params.append(student["id"])
            else:
                sql += " AND 1 = 0"

        if dept_id:
            sql += " AND c.department_id = ?"
            params.append(dept_id)
        if q:
            like = f"%{q}%"
            sql += " AND (c.code LIKE ? OR c.title LIKE ?)"
            params.extend([like, like])

        sql += " GROUP BY c.id ORDER BY c.code ASC"
        courses = db.execute(sql, params).fetchall()
        departments = db.execute("SELECT * FROM departments ORDER BY code ASC").fetchall()

        return render_template(
            "courses/list.html",
            courses=courses,
            departments=departments,
            filters={"q": q, "department_id": dept_id},
        )

    @app.route("/courses/new", methods=["GET", "POST"])
    @role_required("admin")
    def course_new():
        db = get_db()
        departments = db.execute("SELECT * FROM departments ORDER BY code ASC").fetchall()
        teachers = db.execute("SELECT id, employee_id, full_name FROM teachers ORDER BY full_name ASC").fetchall()

        if request.method == "POST":
            code = request.form.get("code", "").strip().upper()
            title = request.form.get("title", "").strip()
            credits = float(request.form.get("credits") or 3.0)
            department_id = request.form.get("department_id") or None
            semester = int(request.form.get("semester") or 1)
            teacher_id = request.form.get("teacher_id") or None
            description = request.form.get("description", "").strip()

            if not code or not title:
                flash("Course Code and Title are required.", "danger")
                return render_template("courses/form.html", course=request.form, departments=departments, teachers=teachers, is_edit=False)

            try:
                cur = db.execute(
                    """INSERT INTO courses (code, title, credits, department_id, semester, teacher_id, description)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (code, title, credits, department_id, semester, teacher_id, description),
                )
                log_activity(db, "Course Created", f"{code} — {title}")
                db.commit()
                flash(f"Course {code} - {title} created.", "success")
                return redirect(url_for("course_detail", id=cur.lastrowid))
            except sqlite3.IntegrityError:
                db.rollback()
                flash("A course with that code already exists.", "danger")

        return render_template("courses/form.html", course=None, departments=departments, teachers=teachers, is_edit=False)

    @app.route("/courses/<int:id>")
    @login_required
    def course_detail(id):
        db = get_db()
        course = db.execute(
            """SELECT c.*, d.code AS dept_code, d.name AS dept_name, t.full_name AS teacher_name, t.email AS teacher_email
               FROM courses c
               LEFT JOIN departments d ON d.id = c.department_id
               LEFT JOIN teachers t ON t.id = c.teacher_id
               WHERE c.id = ?""",
            (id,),
        ).fetchone()
        if not course:
            abort(404)

        role = session.get("role")
        if role == "teacher" and not teacher_owns_course(db, id):
            abort(403)
        elif role == "student":
            me = get_current_student(db)
            enrolled = me and db.execute(
                "SELECT 1 FROM enrollments WHERE student_id = ? AND course_id = ?",
                (me["id"], id),
            ).fetchone()
            if not enrolled:
                abort(403)

        roster = db.execute(
            """SELECT e.id AS enrollment_id, e.term, s.id AS student_pk, s.student_id, s.full_name,
                      s.email, d.code AS dept_code, g.total_marks, g.letter_grade, g.grade_point,
                      (SELECT COUNT(*) FROM attendance a WHERE a.enrollment_id = e.id) AS total_classes,
                      (SELECT SUM(CASE WHEN a.status IN ('Present','Late') THEN 1 ELSE 0 END)
                       FROM attendance a WHERE a.enrollment_id = e.id) AS attended_classes
               FROM enrollments e
               JOIN students s ON s.id = e.student_id
               LEFT JOIN departments d ON d.id = s.department_id
               LEFT JOIN grades g ON g.enrollment_id = e.id
               WHERE e.course_id = ?
               ORDER BY e.term DESC, s.student_id ASC""",
            (id,),
        ).fetchall()

        available_students = db.execute(
            """SELECT s.id, s.student_id, s.full_name, d.code AS dept_code
               FROM students s
               LEFT JOIN departments d ON d.id = s.department_id
               WHERE s.status = 'Active'
               ORDER BY s.student_id ASC"""
        ).fetchall()

        return render_template(
            "courses/detail.html",
            course=course,
            roster=roster,
            available_students=available_students,
        )

    @app.route("/courses/<int:id>/edit", methods=["GET", "POST"])
    @role_required("admin")
    def course_edit(id):
        db = get_db()
        course = db.execute("SELECT * FROM courses WHERE id = ?", (id,)).fetchone()
        if not course:
            abort(404)
        departments = db.execute("SELECT * FROM departments ORDER BY code ASC").fetchall()
        teachers = db.execute("SELECT id, employee_id, full_name FROM teachers ORDER BY full_name ASC").fetchall()

        if request.method == "POST":
            code = request.form.get("code", "").strip().upper()
            title = request.form.get("title", "").strip()
            credits = float(request.form.get("credits") or 3.0)
            department_id = request.form.get("department_id") or None
            semester = int(request.form.get("semester") or 1)
            teacher_id = request.form.get("teacher_id") or None
            description = request.form.get("description", "").strip()

            try:
                db.execute(
                    """UPDATE courses
                       SET code=?, title=?, credits=?, department_id=?, semester=?, teacher_id=?, description=?
                       WHERE id=?""",
                    (code, title, credits, department_id, semester, teacher_id, description, id),
                )
                log_activity(db, "Course Updated", f"{code} — {title}")
                db.commit()
                flash("Course updated successfully.", "success")
                return redirect(url_for("course_detail", id=id))
            except sqlite3.IntegrityError:
                db.rollback()
                flash("Course code already in use.", "danger")

        return render_template("courses/form.html", course=course, departments=departments, teachers=teachers, is_edit=True, course_pk=id)

    @app.route("/courses/<int:id>/delete", methods=["POST"])
    @role_required("admin")
    def course_delete(id):
        db = get_db()
        course = db.execute("SELECT * FROM courses WHERE id = ?", (id,)).fetchone()
        if not course:
            abort(404)
        db.execute("DELETE FROM courses WHERE id = ?", (id,))
        log_activity(db, "Course Deleted", f"{course['code']} — {course['title']}")
        db.commit()
        flash(f"Course {course['code']} deleted.", "info")
        return redirect(url_for("courses_list"))

    @app.route("/enrollments/add", methods=["POST"])
    @role_required("admin")
    def enrollment_add():
        db = get_db()
        student_id = request.form.get("student_id")
        course_id = request.form.get("course_id")
        term = request.form.get("term", current_term_val()).strip() or current_term_val()
        next_page = request.form.get("next", url_for("courses_list"))

        if not student_id or not course_id:
            flash("Please select both a student and a course.", "danger")
            return redirect(next_page)

        try:
            db.execute(
                "INSERT INTO enrollments (student_id, course_id, term) VALUES (?, ?, ?)",
                (student_id, course_id, term),
            )
            st = db.execute("SELECT student_id FROM students WHERE id = ?", (student_id,)).fetchone()
            cr = db.execute("SELECT code FROM courses WHERE id = ?", (course_id,)).fetchone()
            log_activity(db, "Student Enrolled", f"{st['student_id'] if st else student_id} → {cr['code'] if cr else course_id} ({term})")
            db.commit()
            flash("Student enrolled successfully.", "success")
        except sqlite3.IntegrityError:
            flash("Student is already enrolled in this course for the selected term.", "warning")
        return redirect(next_page)

    @app.route("/enrollments/<int:id>/delete", methods=["POST"])
    @role_required("admin")
    def enrollment_delete(id):
        db = get_db()
        enr = db.execute("SELECT * FROM enrollments WHERE id = ?", (id,)).fetchone()
        if not enr:
            abort(404)
        db.execute("DELETE FROM enrollments WHERE id = ?", (id,))
        log_activity(db, "Enrollment Removed", f"Enrollment #{id} removed")
        db.commit()
        flash("Enrollment removed.", "info")
        next_page = request.form.get("next", url_for("course_detail", id=enr["course_id"]))
        return redirect(next_page)

    # ------------------------------------------------------------------
    # Attendance Tracking & Reports
    # ------------------------------------------------------------------
    @app.route("/attendance", methods=["GET", "POST"])
    @role_required("admin", "teacher")
    def attendance_mark():
        db = get_db()
        role = session.get("role")
        if role == "teacher":
            teacher = get_current_teacher(db)
            courses = db.execute(
                "SELECT * FROM courses WHERE teacher_id = ? ORDER BY code ASC",
                (teacher["id"],) if teacher else (-1,),
            ).fetchall()
        else:
            courses = db.execute("SELECT * FROM courses ORDER BY code ASC").fetchall()

        selected_course_id = request.values.get("course_id", type=int)
        selected_date = request.values.get("date") or date.today().isoformat()
        selected_term = request.values.get("term") or current_term_val()

        if selected_course_id and not teacher_owns_course(db, selected_course_id):
            abort(403)

        if request.method == "POST" and selected_course_id:
            enrollment_ids = request.form.getlist("enrollment_id")
            saved = 0
            for eid in enrollment_ids:
                status = request.form.get(f"status_{eid}", "Present")
                if status not in ("Present", "Absent", "Late"):
                    status = "Present"
                remarks = request.form.get(f"remarks_{eid}", "").strip()
                db.execute(
                    """INSERT INTO attendance (enrollment_id, date, status, remarks, marked_by)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(enrollment_id, date)
                       DO UPDATE SET status = excluded.status,
                                     remarks = excluded.remarks,
                                     marked_by = excluded.marked_by""",
                    (eid, selected_date, status, remarks, session["user_id"]),
                )
                saved += 1
            cr = db.execute("SELECT code FROM courses WHERE id = ?", (selected_course_id,)).fetchone()
            log_activity(db, "Attendance Saved", f"{cr['code'] if cr else ''} — {saved} student(s) on {selected_date}")
            db.commit()
            flash(f"Attendance saved for {saved} student(s) on {selected_date}.", "success")
            return redirect(url_for("attendance_mark", course_id=selected_course_id, date=selected_date, term=selected_term))

        roster = []
        selected_course = None
        if selected_course_id:
            selected_course = db.execute("SELECT * FROM courses WHERE id = ?", (selected_course_id,)).fetchone()
            roster = db.execute(
                """SELECT e.id AS enrollment_id, s.student_id, s.full_name,
                          a.status AS existing_status, a.remarks AS existing_remarks
                   FROM enrollments e
                   JOIN students s ON s.id = e.student_id
                   LEFT JOIN attendance a ON a.enrollment_id = e.id AND a.date = ?
                   WHERE e.course_id = ? AND e.term = ?
                   ORDER BY s.student_id ASC""",
                (selected_date, selected_course_id, selected_term),
            ).fetchall()

        terms_rows = db.execute("SELECT DISTINCT term FROM enrollments ORDER BY term DESC").fetchall()
        terms = [r["term"] for r in terms_rows] or [current_term_val()]

        return render_template(
            "attendance/mark.html",
            courses=courses,
            selected_course=selected_course,
            selected_course_id=selected_course_id,
            selected_date=selected_date,
            selected_term=selected_term,
            terms=terms,
            roster=roster,
        )

    @app.route("/attendance/report")
    @login_required
    def attendance_report():
        db = get_db()
        role = session.get("role")

        if role == "student":
            student = get_current_student(db)
            if not student:
                abort(404)
            att_data = calculate_student_attendance(db, student["id"])
            history = db.execute(
                """SELECT a.date, a.status, a.remarks, c.code, c.title, e.term
                   FROM attendance a
                   JOIN enrollments e ON e.id = a.enrollment_id
                   JOIN courses c ON c.id = e.course_id
                   WHERE e.student_id = ?
                   ORDER BY a.date DESC, c.code ASC LIMIT 60""",
                (student["id"],),
            ).fetchall()
            return render_template("attendance/report.html", mode="student", student=student, att_data=att_data, history=history)

        if role == "teacher":
            teacher = get_current_teacher(db)
            courses = db.execute(
                "SELECT * FROM courses WHERE teacher_id = ? ORDER BY code ASC",
                (teacher["id"],) if teacher else (-1,),
            ).fetchall()
        else:
            courses = db.execute("SELECT * FROM courses ORDER BY code ASC").fetchall()

        course_id = request.args.get("course_id", type=int)
        if course_id and not teacher_owns_course(db, course_id):
            abort(403)
        if not course_id and courses:
            course_id = courses[0]["id"]

        summary = []
        selected_course = None
        if course_id:
            selected_course = db.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
            summary = db.execute(
                """SELECT s.id AS student_pk, s.student_id, s.full_name, e.term,
                          COUNT(a.id) AS total_classes,
                          SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present_count,
                          SUM(CASE WHEN a.status = 'Late' THEN 1 ELSE 0 END) AS late_count,
                          SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent_count
                   FROM enrollments e
                   JOIN students s ON s.id = e.student_id
                   LEFT JOIN attendance a ON a.enrollment_id = e.id
                   WHERE e.course_id = ?
                   GROUP BY e.id
                   ORDER BY e.term DESC, s.student_id ASC""",
                (course_id,),
            ).fetchall()

        return render_template(
            "attendance/report.html",
            mode="staff",
            courses=courses,
            selected_course=selected_course,
            summary=summary,
        )

    # ------------------------------------------------------------------
    # Grades & Transcripts (CGPA Calculation)
    # ------------------------------------------------------------------
    @app.route("/grades", methods=["GET", "POST"])
    @role_required("admin", "teacher")
    def grades_enter():
        db = get_db()
        role = session.get("role")
        if role == "teacher":
            teacher = get_current_teacher(db)
            courses = db.execute(
                "SELECT * FROM courses WHERE teacher_id = ? ORDER BY code ASC",
                (teacher["id"],) if teacher else (-1,),
            ).fetchall()
        else:
            courses = db.execute("SELECT * FROM courses ORDER BY code ASC").fetchall()

        selected_course_id = request.values.get("course_id", type=int)
        selected_term = request.values.get("term") or current_term_val()

        if selected_course_id and not teacher_owns_course(db, selected_course_id):
            abort(403)

        if request.method == "POST" and selected_course_id:
            enrollment_ids = request.form.getlist("enrollment_id")
            updated = 0
            for eid in enrollment_ids:
                try:
                    att = max(0.0, min(10.0, float(request.form.get(f"att_{eid}") or 0)))
                    asg = max(0.0, min(20.0, float(request.form.get(f"asg_{eid}") or 0)))
                    mid = max(0.0, min(30.0, float(request.form.get(f"mid_{eid}") or 0)))
                    fin = max(0.0, min(40.0, float(request.form.get(f"fin_{eid}") or 0)))
                except ValueError:
                    continue
                total = round(att + asg + mid + fin, 2)
                letter, gp = compute_grade(total)
                db.execute(
                    """INSERT INTO grades
                       (enrollment_id, attendance_marks, assignment_marks, midterm_marks, final_marks,
                        total_marks, letter_grade, grade_point, updated_by, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(enrollment_id)
                       DO UPDATE SET attendance_marks = excluded.attendance_marks,
                                     assignment_marks = excluded.assignment_marks,
                                     midterm_marks = excluded.midterm_marks,
                                     final_marks = excluded.final_marks,
                                     total_marks = excluded.total_marks,
                                     letter_grade = excluded.letter_grade,
                                     grade_point = excluded.grade_point,
                                     updated_by = excluded.updated_by,
                                     updated_at = excluded.updated_at""",
                    (eid, att, asg, mid, fin, total, letter, gp, session["user_id"], datetime.now().isoformat(timespec="seconds")),
                )
                updated += 1
            cr = db.execute("SELECT code FROM courses WHERE id = ?", (selected_course_id,)).fetchone()
            log_activity(db, "Grades Updated", f"{cr['code'] if cr else ''} — {updated} student(s)")
            db.commit()
            flash(f"Grades saved and CGPA updated for {updated} student(s).", "success")
            return redirect(url_for("grades_enter", course_id=selected_course_id, term=selected_term))

        roster = []
        selected_course = None
        if selected_course_id:
            selected_course = db.execute("SELECT * FROM courses WHERE id = ?", (selected_course_id,)).fetchone()
            roster = db.execute(
                """SELECT e.id AS enrollment_id, s.id AS student_pk, s.student_id, s.full_name,
                          g.attendance_marks, g.assignment_marks, g.midterm_marks, g.final_marks,
                          g.total_marks, g.letter_grade, g.grade_point
                   FROM enrollments e
                   JOIN students s ON s.id = e.student_id
                   LEFT JOIN grades g ON g.enrollment_id = e.id
                   WHERE e.course_id = ? AND e.term = ?
                   ORDER BY s.student_id ASC""",
                (selected_course_id, selected_term),
            ).fetchall()

        terms_rows = db.execute("SELECT DISTINCT term FROM enrollments ORDER BY term DESC").fetchall()
        terms = [r["term"] for r in terms_rows] or [current_term_val()]

        return render_template(
            "grades/enter.html",
            courses=courses,
            selected_course=selected_course,
            selected_course_id=selected_course_id,
            selected_term=selected_term,
            terms=terms,
            roster=roster,
        )

    @app.route("/transcript")
    @app.route("/transcript/<int:student_pk>")
    @login_required
    def transcript(student_pk=None):
        db = get_db()
        role = session.get("role")
        if student_pk is None:
            if role == "student":
                me = get_current_student(db)
                if not me:
                    abort(404)
                student_pk = me["id"]
            else:
                return redirect(url_for("students_list"))
        else:
            if role == "student":
                me = get_current_student(db)
                if not me or me["id"] != student_pk:
                    abort(403)
            elif role == "teacher" and not teacher_teaches_student(db, student_pk):
                abort(403)

        student = db.execute(
            """SELECT s.*, d.code AS dept_code, d.name AS dept_name
               FROM students s
               LEFT JOIN departments d ON d.id = s.department_id
               WHERE s.id = ?""",
            (student_pk,),
        ).fetchone()
        if not student:
            abort(404)

        cgpa_data = calculate_student_cgpa(db, student_pk)
        return render_template("grades/transcript.html", student=student, cgpa_data=cgpa_data)

    # ------------------------------------------------------------------
    # Fee & Payment Tracking
    # ------------------------------------------------------------------
    @app.route("/fees")
    @role_required("admin", "student")
    def fees_list():
        db = get_db()
        role = session.get("role")
        status_filter = request.args.get("status", "").strip()
        q = request.args.get("q", "").strip()

        sql = """
            SELECT f.*, s.student_id AS roll_no, s.full_name AS student_name, d.code AS dept_code
            FROM fees f
            JOIN students s ON s.id = f.student_id
            LEFT JOIN departments d ON d.id = s.department_id
            WHERE 1 = 1
        """
        params = []
        if role == "student":
            me = get_current_student(db)
            if not me:
                abort(404)
            sql += " AND f.student_id = ?"
            params.append(me["id"])
        if status_filter:
            sql += " AND f.status = ?"
            params.append(status_filter)
        if q:
            like = f"%{q}%"
            sql += " AND (f.invoice_no LIKE ? OR s.full_name LIKE ? OR s.student_id LIKE ? OR f.category LIKE ?)"
            params.extend([like, like, like, like])

        sql += " ORDER BY f.created_at DESC, f.id DESC"
        invoices = db.execute(sql, params).fetchall()

        total_due = sum(float(i["amount_due"]) for i in invoices)
        total_paid = sum(float(i["amount_paid"]) for i in invoices)
        outstanding = max(0.0, total_due - total_paid)

        return render_template(
            "fees/list.html",
            invoices=invoices,
            summary={"due": total_due, "paid": total_paid, "outstanding": outstanding},
            filters={"status": status_filter, "q": q},
        )

    @app.route("/fees/new", methods=["GET", "POST"])
    @role_required("admin")
    def fee_new():
        db = get_db()
        students = db.execute(
            "SELECT id, student_id, full_name FROM students WHERE status = 'Active' ORDER BY student_id ASC"
        ).fetchall()

        if request.method == "POST":
            student_id = request.form.get("student_id")
            term = request.form.get("term", current_term_val()).strip()
            category = request.form.get("category", "Tuition Fee").strip()
            amount_due = float(request.form.get("amount_due") or 0)
            amount_paid = float(request.form.get("amount_paid") or 0)
            due_date = request.form.get("due_date") or date.today().isoformat()
            payment_method = request.form.get("payment_method", "").strip() or None
            notes = request.form.get("notes", "").strip()

            if not student_id or amount_due <= 0:
                flash("Please select a student and enter a valid amount.", "danger")
                return render_template("fees/form.html", students=students)

            seq = db.execute("SELECT COALESCE(MAX(id), 0) + 1001 FROM fees").fetchone()[0]
            invoice_no = f"INV-{date.today().year}-{seq}"
            paid_date = date.today().isoformat() if amount_paid > 0 else None
            status = compute_fee_status(amount_due, amount_paid, due_date)

            db.execute(
                """INSERT INTO fees
                   (invoice_no, student_id, term, category, amount_due, amount_paid, due_date, paid_date, status, payment_method, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (invoice_no, student_id, term, category, amount_due, amount_paid, due_date, paid_date, status, payment_method, notes),
            )
            log_activity(db, "Invoice Created", f"{invoice_no} ({category} — {amount_due:,.0f})")
            db.commit()
            flash(f"Invoice {invoice_no} created ({status}).", "success")
            return redirect(url_for("fees_list"))

        return render_template("fees/form.html", students=students)

    @app.route("/fees/<int:id>/pay", methods=["POST"])
    @role_required("admin")
    def fee_pay(id):
        db = get_db()
        inv = db.execute("SELECT * FROM fees WHERE id = ?", (id,)).fetchone()
        if not inv:
            abort(404)

        try:
            payment = float(request.form.get("payment_amount") or 0)
        except ValueError:
            payment = 0.0
        method = request.form.get("payment_method", "Cash").strip() or "Cash"

        if payment <= 0:
            flash("Enter a positive payment amount.", "danger")
            return redirect(url_for("fees_list"))

        new_paid = min(float(inv["amount_due"]), float(inv["amount_paid"]) + payment)
        new_status = compute_fee_status(inv["amount_due"], new_paid, inv["due_date"])
        db.execute(
            "UPDATE fees SET amount_paid=?, paid_date=?, status=?, payment_method=? WHERE id=?",
            (new_paid, date.today().isoformat(), new_status, method, id),
        )
        log_activity(db, "Payment Recorded", f"{inv['invoice_no']} — {payment:,.0f} via {method} ({new_status})")
        db.commit()
        flash(f"Payment recorded for {inv['invoice_no']}. Status: {new_status}.", "success")
        return redirect(url_for("fees_list"))

    @app.route("/fees/<int:id>/receipt")
    @login_required
    def fee_receipt(id):
        db = get_db()
        inv = db.execute(
            """SELECT f.*, s.id AS student_pk, s.student_id AS roll_no, s.full_name AS student_name,
                      s.email, s.phone, d.name AS dept_name, s.semester
               FROM fees f
               JOIN students s ON s.id = f.student_id
               LEFT JOIN departments d ON d.id = s.department_id
               WHERE f.id = ?""",
            (id,),
        ).fetchone()
        if not inv:
            abort(404)
        if session.get("role") == "student":
            me = get_current_student(db)
            if not me or me["id"] != inv["student_pk"]:
                abort(403)
        elif session.get("role") == "teacher":
            abort(403)
        return render_template("fees/receipt.html", inv=inv)

    @app.route("/fees/<int:id>/delete", methods=["POST"])
    @role_required("admin")
    def fee_delete(id):
        db = get_db()
        inv = db.execute("SELECT invoice_no FROM fees WHERE id = ?", (id,)).fetchone()
        if not inv:
            abort(404)
        db.execute("DELETE FROM fees WHERE id = ?", (id,))
        log_activity(db, "Invoice Deleted", f"{inv['invoice_no']}")
        db.commit()
        flash(f"Invoice {inv['invoice_no']} deleted.", "info")
        return redirect(url_for("fees_list"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
