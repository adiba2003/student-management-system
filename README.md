# Student Management System (Real-Time Edition)

A full-stack **Student Management System** built with **Python Flask**, **SQLite (normalized 3NF schema)**, and **modern responsive HTML/CSS/JS**. Starts clean with **zero hardcoded demo accounts** — create your real administrator account via the first-time setup wizard, and let students self-register directly.

---

## Features

- **Role-Based Account Creation (`/register`)** — Create real **Student**, **Teacher**, or **Admin** accounts directly from the registration screen with dynamic role-specific fields.
- **Role-Based Access Control (RBAC)** — Separate views and strict permissions for **Admin**, **Teacher**, and **Student**.
- **Real-Time Dashboard & Live Activity Feed** — Auto-refreshes KPIs, server clock, and audit logs every 5 seconds via `/api/live/stats`.
- **Student CRUD & CSV Export** — Add, edit, delete (cascade), search, filter (department, semester, status), and export CSV.
- **Teachers & Courses** — Faculty management, course catalog, teacher assignment, and quick enroll/unenroll.
- **Attendance Tracking** — Bulk daily attendance marking (`Present` / `Late` / `Absent`) with "All Present / All Absent" shortcuts and 75% warning reports.
- **Grades & Automated CGPA** — Component marks (`Att 10 + Assign 20 + Mid 30 + Final 40`), live grade preview, **4.00 UGC grading scale**, term GPA / CGPA, and **printable academic transcripts**.
- **Fee & Payment Tracking** — Create invoices, record partial or full payments (`bKash`, `Nagad`, `Bank Transfer`, `Card`, `Cash`), automatic status calculation, and **printable receipts**.
- **System Settings (`/settings`)** — Admin can update portal name, institution name, current term, currency symbol, and manage departments.

---

## Quick Start (Windows PowerShell)

```powershell
cd student-management-system

# Run the application:
.venv\Scripts\python.exe app.py
```

Open **http://127.0.0.1:5000** in your browser:
1. It opens directly on the clean **Sign In (`/login`)** page (no admin setup wizard, no demo accounts).
2. Click **Create an account (`/register`)** to register a real **Student**, **Teacher**, or **Admin** account.

*(Note: `seed.py` is kept only as an optional manual file and is **never** executed automatically.)*

---

## Security Practices

- Password hashing via `werkzeug.security` (`generate_password_hash` / `check_password_hash`)
- Parameterized SQL queries (`?` placeholders) everywhere to prevent SQL injection
- Session-based CSRF protection on all `POST` requests
- Role decorators + ownership checks returning `403 Forbidden` on unauthorized URL tampering
- Foreign key integrity (`PRAGMA foreign_keys = ON`) with `ON DELETE CASCADE`
