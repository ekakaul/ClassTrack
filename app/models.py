from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Integer, String, Time, UniqueConstraint
from sqlalchemy.orm import relationship
from .database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(String, default="student", nullable=False)  # "admin" (teacher) or "student"
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    logs = relationship("AttendanceLog", back_populates="user", cascade="all, delete-orphan")


class ClassSession(Base):
    __tablename__ = "class_sessions"

    id = Column(Integer, primary_key=True, index=True)
    course_code = Column(String, nullable=False)  # e.g., "CS-101"
    title = Column(String, nullable=False)        # e.g., "Lecture 4: Trees"
    date = Column(Date, nullable=False, index=True)
    cutoff_time = Column(Time, nullable=False)    # Arrivals after this are "late"
    is_open = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    logs = relationship("AttendanceLog", back_populates="session", cascade="all, delete-orphan")


class AttendanceLog(Base):
    __tablename__ = "attendance_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("class_sessions.id"), nullable=False)
    date = Column(Date, nullable=False, index=True)
    status = Column(String, default="present", nullable=False)  # "present", "late", "absent"
    verified = Column(Boolean, default=False, nullable=False)   # True once teacher verifies
    check_in_time = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="logs")
    session = relationship("ClassSession", back_populates="logs")

    # Enforce one attendance record per student per class session
    __table_args__ = (UniqueConstraint("user_id", "session_id", name="uq_user_session"),)