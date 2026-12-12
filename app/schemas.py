from datetime import date, datetime, time
from typing import Literal, Optional
from pydantic import BaseModel, EmailStr


class UserCreate(BaseModel):
    name: str
    email: EmailStr
    password: str = "student123"
    role: Literal["teacher", "student"] = "student"


class UserResponse(BaseModel):
    id: int
    name: str
    email: str
    role: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ClassSessionCreate(BaseModel):
    course_code: str
    title: str
    date: date
    cutoff_time: time


class ClassSessionResponse(BaseModel):
    id: int
    course_code: str
    title: str
    date: date
    cutoff_time: time
    is_open: bool

    model_config = {"from_attributes": True}


class AttendanceResponse(BaseModel):
    id: int
    user_id: int
    session_id: int
    date: date
    status: str
    verified: bool
    check_in_time: Optional[datetime]

    model_config = {"from_attributes": True}