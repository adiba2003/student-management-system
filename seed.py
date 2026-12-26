"""Idempotent database seeder for EduTrack Student Management System."""
from datetime import date, timedelta
from werkzeug.security import generate_password_hash
from utils import compute_grade, compute_fee_status


def seed_database(db):
    """Populate database with realistic demo data if it is currently empty."""
    existing = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if existing > 0:
        return False

    # 1. Departments
    departments = [
        ("CSE", "Computer Science & Engineering"),
        ("EEE", "Electrical & Electronic Engineering"),
        ("BBA", "Business Administration"),
        ("ENG", "English Literature & Linguistics"),
    ]
    dept_ids = {}
    for code, name in departments:
        cur = db.execute("INSERT INTO departments (code, name) VALUES (?, ?)", (code, name))
        dept_ids[code] = cur.lastrowid

    # 2. Admin User
    db.execute(
        "INSERT INTO users (username, password_hash, role, full_name, email) VALUES (?, ?, ?, ?, ?)",
        ("admin", generate_password_hash("admin123"), "admin", "System Administrator", "admin@edutrack.edu"),
    )

    # 3. Teachers (with login accounts)
    teacher_data = [
        ("teacher1", "teacher123", "TCH-001", "Dr. Mahmudul Hasan", "mahmud@edutrack.edu", "+880 1711-200101", "CSE", "Professor", "2018-03-10"),
        ("teacher2", "teacher123", "TCH-002", "Nusrat Jahan", "nusrat@edutrack.edu", "+880 1711-200102", "EEE", "Assistant Professor", "2020-08-15"),
        ("teacher3", "teacher123", "TCH-003", "Tanvir Ahmed", "tanvir@edutrack.edu", "+880 1711-200103", "CSE", "Lecturer", "2022-01-05"),
        ("teacher4", "teacher123", "TCH-004", "Farhana Rahman", "farhana@edutrack.edu", "+880 1711-200104", "BBA", "Associate Professor", "2019-06-20"),
    ]
    teacher_ids = {}
    for uname, pwd, emp_id, name, email, phone, dcode, desig, joined in teacher_data:
        u_cur = db.execute(
            "INSERT INTO users (username, password_hash, role, full_name, email) VALUES (?, ?, 'teacher', ?, ?)",
            (uname, generate_password_hash(pwd), name, email),
        )
        t_cur = db.execute(
            """INSERT INTO teachers (user_id, employee_id, full_name, email, phone, department_id, designation, joined_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (u_cur.lastrowid, emp_id, name, email, phone, dept_ids[dcode], desig, joined),
        )
        teacher_ids[emp_id] = t_cur.lastrowid

    # 4. Students (first 2 have demo logins 'student1' / 'student2'; rest also get accounts using lowercase student_id)
    student_data = [
        ("student1", "student123", "2024-CSE-001", "Arafat Hossain", "arafat@student.edu", "+880 1812-300001", "Male", "2004-04-12", "Mirpur-10, Dhaka", "CSE", 4, "2024", "Active"),
        ("student2", "student123", "2024-CSE-002", "Tasnim Akter", "tasnim@student.edu", "+880 1812-300002", "Female", "2004-07-25", "Dhanmondi, Dhaka", "CSE", 4, "2024", "Active"),
        ("2024-cse-003", "student123", "2024-CSE-003", "Rafiqul Islam", "rafiq@student.edu", "+880 1812-300003", "Male", "2003-11-08", "Uttara, Dhaka", "CSE", 4, "2024", "Active"),
        ("2024-cse-004", "student123", "2024-CSE-004", "Sadia Afrin", "sadia@student.edu", "+880 1812-300004", "Female", "2004-02-19", "Mohammadpur, Dhaka", "CSE", 2, "2025", "Active"),
        ("2024-cse-005", "student123", "2024-CSE-005", "Mehedi Hasan", "mehedi@student.edu", "+880 1812-300005", "Male", "2003-09-30", "Banani, Dhaka", "CSE", 6, "2023", "Active"),
        ("2024-eee-001", "student123", "2024-EEE-001", "Nabila Chowdhury", "nabila@student.edu", "+880 1812-300006", "Female", "2004-05-14", "Gulshan, Dhaka", "EEE", 4, "2024", "Active"),
        ("2024-eee-002", "student123", "2024-EEE-002", "Imran Karim", "imran@student.edu", "+880 1812-300007", "Male", "2003-12-03", "Khilgaon, Dhaka", "EEE", 4, "2024", "Active"),
        ("2024-eee-003", "student123", "2024-EEE-003", "Jannatul Ferdous", "jannat@student.edu", "+880 1812-300008", "Female", "2004-01-22", "Bashundhara, Dhaka", "EEE", 2, "2025", "Active"),
        ("2024-bba-001", "student123", "2024-BBA-001", "Shakib Al Mamun", "shakib@student.edu", "+880 1812-300009", "Male", "2003-08-17", "Motijheel, Dhaka", "BBA", 4, "2024", "Active"),
        ("2024-bba-002", "student123", "2024-BBA-002", "Maliha Islam", "maliha@student.edu", "+880 1812-300010", "Female", "2004-03-09", "Wari, Dhaka", "BBA", 4, "2024", "Active"),
        ("2023-cse-010", "student123", "2023-CSE-010", "Fahim Shahriar", "fahim@student.edu", "+880 1812-300011", "Male", "2002-06-11", "Agrabad, Chattogram", "CSE", 8, "2022", "Graduated"),
        ("2024-eng-001", "student123", "2024-ENG-001", "Anika Tabassum", "anika@student.edu", "+880 1812-300012", "Female", "2004-10-28", "Zindabazar, Sylhet", "ENG", 2, "2025", "Active"),
    ]
    student_ids = {}
    for uname, pwd, sid, name, email, phone, gender, dob, addr, dcode, sem, batch, status in student_data:
        u_cur = db.execute(
            "INSERT INTO users (username, password_hash, role, full_name, email) VALUES (?, ?, 'student', ?, ?)",
            (uname, generate_password_hash(pwd), name, email),
        )
        s_cur = db.execute(
            """INSERT INTO students
               (user_id, student_id, full_name, email, phone, gender, date_of_birth, address, department_id, semester, batch, status, enrolled_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (u_cur.lastrowid, sid, name, email, phone, gender, dob, addr, dept_ids[dcode], sem, batch, status, f"{batch}-01-15"),
        )
        student_ids[sid] = s_cur.lastrowid

    # 5. Courses
    course_data = [
        ("CSE-201", "Data Structures & Algorithms", 3.0, "CSE", 4, "TCH-001", "Core linear and non-linear data structures, sorting, searching, and graph algorithms."),
        ("CSE-205", "Database Management Systems", 3.0, "CSE", 4, "TCH-001", "Relational algebra, ER modeling, SQL, normalization, indexing, and transactions."),
        ("CSE-207", "Software Engineering", 3.0, "CSE", 4, "TCH-003", "SDLC models, agile workflows, requirements engineering, UML, and testing."),
        ("CSE-101", "Structured Programming", 3.0, "CSE", 2, "TCH-003", "Fundamentals of programming, control flow, functions, arrays, and file I/O."),
        ("EEE-201", "Circuit Analysis II", 3.0, "EEE", 4, "TCH-002", "AC steady-state analysis, phasors, resonance, and three-phase circuits."),
        ("EEE-203", "Digital Logic Design", 3.0, "EEE", 4, "TCH-002", "Boolean algebra, combinational and sequential logic, flip-flops, and counters."),
        ("BBA-201", "Financial Accounting", 3.0, "BBA", 4, "TCH-004", "Accounting cycle, journal entries, ledgers, and financial statement analysis."),
        ("BBA-203", "Principles of Management", 3.0, "BBA", 4, "TCH-004", "Planning, organizing, leading, and controlling in modern organizations."),
    ]
    course_ids = {}
    for code, title, credits, dcode, sem, emp_id, desc in course_data:
        cur = db.execute(
            """INSERT INTO courses (code, title, credits, department_id, semester, teacher_id, description)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (code, title, credits, dept_ids[dcode], sem, teacher_ids[emp_id], desc),
        )
        course_ids[code] = cur.lastrowid

    # 6. Enrollments (Spring 2026 completed + Fall 2026 current)
    enrollments_spec = [
        # CSE Fall 2026
        ("2024-CSE-001", "CSE-201", "Fall 2026"),
        ("2024-CSE-001", "CSE-205", "Fall 2026"),
        ("2024-CSE-001", "CSE-207", "Fall 2026"),
        ("2024-CSE-002", "CSE-201", "Fall 2026"),
        ("2024-CSE-002", "CSE-205", "Fall 2026"),
        ("2024-CSE-002", "CSE-207", "Fall 2026"),
        ("2024-CSE-003", "CSE-201", "Fall 2026"),
        ("2024-CSE-003", "CSE-205", "Fall 2026"),
        ("2024-CSE-003", "CSE-207", "Fall 2026"),
        ("2024-CSE-004", "CSE-101", "Fall 2026"),
        ("2024-CSE-005", "CSE-205", "Fall 2026"),
        # Prior term for realistic CGPA trend
        ("2024-CSE-001", "CSE-101", "Spring 2026"),
        ("2024-CSE-002", "CSE-101", "Spring 2026"),
        ("2024-CSE-003", "CSE-101", "Spring 2026"),
        # EEE Fall 2026
        ("2024-EEE-001", "EEE-201", "Fall 2026"),
        ("2024-EEE-001", "EEE-203", "Fall 2026"),
        ("2024-EEE-002", "EEE-201", "Fall 2026"),
        ("2024-EEE-002", "EEE-203", "Fall 2026"),
        ("2024-EEE-003", "EEE-201", "Fall 2026"),
        # BBA Fall 2026
        ("2024-BBA-001", "BBA-201", "Fall 2026"),
        ("2024-BBA-001", "BBA-203", "Fall 2026"),
        ("2024-BBA-002", "BBA-201", "Fall 2026"),
        ("2024-BBA-002", "BBA-203", "Fall 2026"),
    ]
    enrollment_ids = {}
    for sid, ccode, term in enrollments_spec:
        cur = db.execute(
            "INSERT INTO enrollments (student_id, course_id, term) VALUES (?, ?, ?)",
            (student_ids[sid], course_ids[ccode], term),
        )
        enrollment_ids[(sid, ccode, term)] = cur.lastrowid

    # 7. Grades (attendance 10, assignment 20, midterm 30, final 40)
    grades_spec = [
        # Spring 2026
        (("2024-CSE-001", "CSE-101", "Spring 2026"), 9, 18, 25, 34),
        (("2024-CSE-002", "CSE-101", "Spring 2026"), 10, 19, 27, 36),
        (("2024-CSE-003", "CSE-101", "Spring 2026"), 7, 14, 19, 26),
        # Fall 2026
        (("2024-CSE-001", "CSE-201", "Fall 2026"), 9, 17, 24, 33),
        (("2024-CSE-001", "CSE-205", "Fall 2026"), 10, 19, 26, 35),
        (("2024-CSE-001", "CSE-207", "Fall 2026"), 8, 16, 22, 29),
        (("2024-CSE-002", "CSE-201", "Fall 2026"), 10, 18, 26, 35),
        (("2024-CSE-002", "CSE-205", "Fall 2026"), 9, 18, 25, 34),
        (("2024-CSE-002", "CSE-207", "Fall 2026"), 9, 17, 23, 30),
        (("2024-CSE-003", "CSE-201", "Fall 2026"), 6, 12, 16, 22),
        (("2024-CSE-003", "CSE-205", "Fall 2026"), 7, 14, 20, 27),
        (("2024-CSE-003", "CSE-207", "Fall 2026"), 8, 15, 21, 25),
        (("2024-CSE-004", "CSE-101", "Fall 2026"), 9, 16, 22, 31),
        (("2024-CSE-005", "CSE-205", "Fall 2026"), 8, 15, 21, 28),
        (("2024-EEE-001", "EEE-201", "Fall 2026"), 9, 18, 25, 33),
        (("2024-EEE-001", "EEE-203", "Fall 2026"), 10, 19, 27, 35),
        (("2024-EEE-002", "EEE-201", "Fall 2026"), 7, 13, 18, 24),
        (("2024-EEE-002", "EEE-203", "Fall 2026"), 8, 15, 20, 27),
        (("2024-BBA-001", "BBA-201", "Fall 2026"), 9, 17, 24, 32),
        (("2024-BBA-001", "BBA-203", "Fall 2026"), 9, 16, 23, 30),
        (("2024-BBA-002", "BBA-201", "Fall 2026"), 10, 19, 28, 37),
        (("2024-BBA-002", "BBA-203", "Fall 2026"), 9, 18, 25, 33),
    ]
    admin_id = db.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()[0]
    for key, att, asg, mid, fin in grades_spec:
        eid = enrollment_ids[key]
        total = att + asg + mid + fin
        letter, gp = compute_grade(total)
        db.execute(
            """INSERT INTO grades
               (enrollment_id, attendance_marks, assignment_marks, midterm_marks, final_marks, total_marks, letter_grade, grade_point, updated_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (eid, att, asg, mid, fin, total, letter, gp, admin_id),
        )

    # 8. Attendance (6 recent class sessions per Fall 2026 enrollment)
    today = date.today()
    session_dates = [(today - timedelta(days=d)).isoformat() for d in [16, 13, 10, 7, 4, 1]]
    pattern_map = {
        "2024-CSE-001": ["Present", "Present", "Present", "Late", "Present", "Present"],
        "2024-CSE-002": ["Present", "Present", "Present", "Present", "Present", "Present"],
        "2024-CSE-003": ["Present", "Absent", "Absent", "Late", "Present", "Absent"],
        "2024-CSE-004": ["Present", "Present", "Late", "Present", "Present", "Present"],
        "2024-CSE-005": ["Present", "Absent", "Present", "Present", "Late", "Present"],
        "2024-EEE-001": ["Present", "Present", "Present", "Present", "Late", "Present"],
        "2024-EEE-002": ["Present", "Absent", "Present", "Absent", "Present", "Present"],
        "2024-EEE-003": ["Present", "Present", "Present", "Present", "Present", "Late"],
        "2024-BBA-001": ["Present", "Present", "Late", "Present", "Present", "Present"],
        "2024-BBA-002": ["Present", "Present", "Present", "Present", "Present", "Present"],
    }
    for (sid, ccode, term), eid in enrollment_ids.items():
        if term != "Fall 2026":
            continue
        statuses = pattern_map.get(sid, ["Present"] * 6)
        for idx, sdate in enumerate(session_dates):
            st = statuses[idx % len(statuses)]
            db.execute(
                "INSERT INTO attendance (enrollment_id, date, status, marked_by) VALUES (?, ?, ?, ?)",
                (eid, sdate, st, admin_id),
            )

    # 9. Fees
    fees_spec = [
        ("INV-2026-1001", "2024-CSE-001", "Fall 2026", "Tuition Fee", 45000, 45000, (today - timedelta(days=20)).isoformat(), (today - timedelta(days=25)).isoformat(), "bKash", "Full semester tuition"),
        ("INV-2026-1002", "2024-CSE-001", "Fall 2026", "Lab Fee", 6000, 0, (today + timedelta(days=15)).isoformat(), None, None, "DBMS & DSA laboratory fee"),
        ("INV-2026-1003", "2024-CSE-002", "Fall 2026", "Tuition Fee", 45000, 45000, (today - timedelta(days=20)).isoformat(), (today - timedelta(days=22)).isoformat(), "Bank Transfer", "Paid in full"),
        ("INV-2026-1004", "2024-CSE-003", "Fall 2026", "Tuition Fee", 45000, 20000, (today + timedelta(days=10)).isoformat(), (today - timedelta(days=12)).isoformat(), "Nagad", "First installment received"),
        ("INV-2026-1005", "2024-CSE-004", "Fall 2026", "Tuition Fee", 42000, 0, (today - timedelta(days=5)).isoformat(), None, None, "Pending semester tuition"),
        ("INV-2026-1006", "2024-CSE-005", "Fall 2026", "Exam Fee", 4500, 4500, (today - timedelta(days=10)).isoformat(), (today - timedelta(days=11)).isoformat(), "Cash", "Midterm + Final exam fee"),
        ("INV-2026-1007", "2024-EEE-001", "Fall 2026", "Tuition Fee", 44000, 44000, (today - timedelta(days=18)).isoformat(), (today - timedelta(days=19)).isoformat(), "Bank Transfer", "Paid via Sonali Bank"),
        ("INV-2026-1008", "2024-EEE-002", "Fall 2026", "Tuition Fee", 44000, 25000, (today + timedelta(days=20)).isoformat(), (today - timedelta(days=8)).isoformat(), "bKash", "Partial payment"),
        ("INV-2026-1009", "2024-BBA-001", "Fall 2026", "Tuition Fee", 38000, 0, (today + timedelta(days=12)).isoformat(), None, None, "Fall 2026 tuition invoice"),
        ("INV-2026-1010", "2024-BBA-002", "Fall 2026", "Tuition Fee", 38000, 38000, (today - timedelta(days=15)).isoformat(), (today - timedelta(days=16)).isoformat(), "Card", "Cleared"),
    ]
    for inv, sid, term, cat, due, paid, due_d, paid_d, method, notes in fees_spec:
        status = compute_fee_status(due, paid, due_d)
        db.execute(
            """INSERT INTO fees
               (invoice_no, student_id, term, category, amount_due, amount_paid, due_date, paid_date, status, payment_method, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (inv, student_ids[sid], term, cat, due, paid, due_d, paid_d, status, method, notes),
        )

    db.commit()
    return True
