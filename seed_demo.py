from datetime import datetime, time, timedelta, timezone

from app import models
from app.database import Base, SessionLocal, engine
from app.main import TEACHER_EMAIL, TEACHER_NAME, TEACHER_PASSWORD, hash_password


def reset_and_seed():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        # 1. Pre-provisioned Teacher Account
        teacher = models.User(
            name=TEACHER_NAME,
            email=TEACHER_EMAIL,
            password_hash=hash_password(TEACHER_PASSWORD),
            role="teacher",
        )
        db.add(teacher)

        # 2. Six Demo Students with distinct attendance profiles
        student_profiles = [
            (
                "Alice Student",
                "student@university.edu",
                "high",
            ),  # ~92% attendance, punctual
            (
                "Rohan Verma",
                "rohan@university.edu",
                "high",
            ),  # ~92% attendance, punctual
            (
                "Meera Nair",
                "meera@university.edu",
                "late_prone",
            ),  # ~83% attendance, often late
            ("Kabir Das", "kabir@university.edu", "borderline"),  # 75% exact threshold
            (
                "Priya Sen",
                "priya@university.edu",
                "defaulter",
            ),  # ~58% attendance (<75% alert)
            (
                "Arjun Rao",
                "arjun@university.edu",
                "defaulter",
            ),  # ~42% attendance (<75% alert)
        ]

        students = []
        for name, email, _ in student_profiles:
            s = models.User(
                name=name,
                email=email,
                password_hash=hash_password("student123"),
                role="student",
            )
            db.add(s)
            students.append(s)

        db.flush()

        # 3. Twelve Historical Class Sessions across 3 Courses (last 12 days)
        today = datetime.now(timezone.utc).date()
        courses = [
            ("CS101", "Data Structures"),
            ("MA202", "Probability & Statistics"),
            ("EC305", "Digital Signal Processing"),
        ]

        historical_sessions = []
        for idx in range(12, 0, -1):
            sess_date = today - timedelta(days=idx)
            code, title = courses[idx % len(courses)]
            sess = models.ClassSession(
                course_code=code,
                title=f"{title} — Lecture {(13 - idx)}",
                date=sess_date,
                cutoff_time=time(9, 15),
                is_open=False,
            )
            db.add(sess)
            historical_sessions.append(sess)

        db.flush()

        # 4. Deterministic Attendance Logs matching each student's profile
        patterns = {
            "high": [
                "present",
                "present",
                "present",
                "present",
                "present",
                "present",
                "present",
                "present",
                "present",
                "present",
                "late",
                "absent",
            ],
            "late_prone": [
                "late",
                "present",
                "late",
                "present",
                "late",
                "present",
                "late",
                "present",
                "present",
                "late",
                "absent",
                "absent",
            ],
            "borderline": [
                "present",
                "present",
                "late",
                "present",
                "present",
                "late",
                "present",
                "present",
                "late",
                "absent",
                "absent",
                "absent",
            ],
            "defaulter": [
                "present",
                "late",
                "absent",
                "present",
                "absent",
                "absent",
                "present",
                "late",
                "absent",
                "absent",
                "present",
                "absent",
            ],
        }

        for s_idx, (student, (_, _, profile)) in enumerate(
            zip(students, student_profiles)
        ):
            seq = patterns[profile]
            for c_idx, sess in enumerate(historical_sessions):
                status_val = seq[(c_idx + s_idx) % len(seq)]
                if status_val == "absent":
                    continue  # Unmarked / absent
                offset_min = 5 if status_val == "present" else 22
                ci_dt = datetime.combine(
                    sess.date, time(9, offset_min), tzinfo=timezone.utc
                )
                db.add(
                    models.AttendanceLog(
                        user_id=student.id,
                        session_id=sess.id,
                        date=sess.date,
                        status=status_val,
                        verified=True,
                        check_in_time=ci_dt,
                    )
                )

        # 5. One Open Class Today for Live Demo Check-In & Verification
        live_class = models.ClassSession(
            course_code="CS101",
            title="Live Demo: Complexity Analysis",
            date=today,
            cutoff_time=time(23, 59),
            is_open=True,
        )
        db.add(live_class)
        db.commit()

        print("Demo database seeded with 12 historical sessions + 1 live class!")
        print(f"  Teacher Login -> {TEACHER_EMAIL} / {TEACHER_PASSWORD}")
        print("  Student Login -> student@university.edu / student123 (Alice Student)")
    finally:
        db.close()


if __name__ == "__main__":
    reset_and_seed()
