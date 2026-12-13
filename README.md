# ClassTrack — Student Attendance Analysis System

A role-based classroom attendance tracking and statistical analysis web application built with **FastAPI**, **SQLAlchemy (SQLite)**, **Jinja2**, **Tailwind CSS**, and **Chart.js**.

---

## Key Features

### 1. Role-Separated Authentication & Access Control

- **Student Portal (`/student/login`, `/student`):** Registered students sign in with their email and password to view scheduled classes for the current date and mark their own class-wise attendance.
- **Teacher Dashboard (`/login`, `/dashboard`):** Pre-provisioned faculty accounts create class sessions, register student accounts, open or close check-in windows, and verify or override submitted attendance records.
- **Protected REST API (`/users/`, `/sessions/`):** Programmatic endpoints guarded by `X-API-Key` header authentication.

### 2. Two-Step Verification Workflow

- **Automated Classification:** When a student checks in, the system compares the submission timestamp against the session's `cutoff_time` and records the status as `present` or `late` with `verified = False` (_Pending Teacher Review_).
- **Faculty Audit:** Teachers inspect each class roster in `/dashboard` and confirm submissions individually or in bulk (**Verify All Marked**), or adjust inaccurate entries (`Present`, `Late`, `Absent`).

### 3. Statistical Analysis & Reporting (`/reports`)

- **Attendance Rate:**
  $$\text{Attendance Rate} = \frac{\text{Present} + \text{Late}}{\text{Total Classes Held}} \times 100$$
- **Punctuality Ratio:**
  $$\text{Punctuality Ratio} = \frac{\text{Present}}{\text{Present} + \text{Late}} \times 100$$
- **75% Defaulter Detection:** Automatically flags students below the 75% minimum attendance threshold and provides a one-click **Defaulters Only (<75%)** filter across both the web view and CSV exports (`/reports/export.csv`).
- **Visual Analytics:** Interactive **Chart.js** daily attendance trend line chart and course-wise comparison bar chart.

---

## Database Schema

- **`users`**: `id`, `name`, `email` (unique), `password_hash` (`PBKDF2-SHA256`), `role` (`teacher` | `student`), `created_at`
- **`class_sessions`**: `id`, `course_code`, `title`, `date`, `cutoff_time`, `is_open`, `created_at`
- **`attendance_logs`**: `id`, `user_id` (FK), `session_id` (FK), `date`, `status` (`present` | `late` | `absent`), `verified` (boolean), `check_in_time` — enforced with `UniqueConstraint("user_id", "session_id")` to prevent duplicate check-ins.

---

## Project Structure

```text
AteFast/
├── app/
│   ├── __init__.py
│   ├── database.py      # SQLAlchemy engine & session setup
│   ├── main.py          # FastAPI routes, auth, verification & analytics engine
│   ├── models.py        # User, ClassSession, and AttendanceLog ORM models
│   └── schemas.py       # Pydantic request/response schemas
├── templates/
│   ├── base.html
│   ├── dashboard.html
│   ├── login.html
│   ├── reports.html
│   ├── student_login.html
│   └── student_portal.html
├── tests/
│   └── test_attendance.py
├── seed_demo.py         # Resets DB and seeds multi-week demo dataset
├── .env.example
├── pyproject.toml
├── requirements.txt
└── README.md
```

---

## Local Setup & Demo Walkthrough

1. **Activate the virtual environment and install dependencies:**

   ```bash
   source venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**

   ```bash
   cp .env.example .env
   ```

3. **Seed the multi-week demo dataset (1 teacher, 6 students, 12 historical sessions + 1 live session today):**

   ```bash
   python3 seed_demo.py
   ```

4. **Start the development server:**

   ```bash
   uvicorn app.main:app --reload
   ```

5. **Run the automated test suite:**
   ```bash
   pytest -v
   ```

---

## Demo Credentials

- **Teacher Dashboard (`/login`):** `teacher@university.edu` / `teacher123`
- **Student Portal (`/student/login`):** `student@university.edu` / `student123` _(Alice Student)_
