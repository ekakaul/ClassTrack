import os
from datetime import datetime, time, timezone
from app import models
from app.database import Base, SessionLocal, engine
from app.main import TEACHER_EMAIL, TEACHER_NAME, TEACHER_PASSWORD, hash_password


def reset_and_seed():
    # 1. Drop all existing tables and recreate fresh ones
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        # 2. Create the single Teacher (Admin) account
        teacher = models.User(
            name=TEACHER_NAME,
            email=TEACHER_EMAIL,
            password_hash=hash_password(TEACHER_PASSWORD),
            role="teacher",
        )

        # 3. Create the single Student account
        student = models.User(
            name="Alice Student",
            email="student@university.edu",
            password_hash=hash_password("student123"),
            role="student",
        )

        db.add_all([teacher, student])
        db.flush()

        # 4. Create one open sample class for today so the demo is ready immediately
        today = datetime.now(timezone.utc).date()
        sample_class = models.ClassSession(
            course_code="CS101",
            title="Introduction to Algorithms",
            date=today,
            cutoff_time=time(23, 59),  # Set late in the day so demo check-in marks "Present"
            is_open=True,
        )
        db.add(sample_class)
        db.commit()

        print("Database wiped and seeded successfully!")
        print(f"  Teacher Login -> Email: {teacher.email} | Password: {TEACHER_PASSWORD}")
        print(f"  Student Login -> Email: {student.email} | Password: student123")
        print(f"  Sample Class  -> {sample_class.course_code}: {sample_class.title} ({today})")
    finally:
        db.close()


if __name__ == "__main__":
    reset_and_seed()