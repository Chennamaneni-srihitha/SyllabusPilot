from datetime import date, datetime, timezone
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TASK_TYPE_VALUES = ("ASSIGNMENT", "EXAM", "QUIZ", "PROJECT", "READING")
TASK_STATUS_VALUES = ("TODO", "IN_PROGRESS", "COMPLETED")

TaskType = Literal["ASSIGNMENT", "EXAM", "QUIZ", "PROJECT", "READING"]
TaskStatus = Literal["TODO", "IN_PROGRESS", "COMPLETED"]

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _clean_required_text(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be blank.")
    return cleaned


def _normalize_utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("due_date must include a timezone offset or 'Z'.")
    return value.astimezone(timezone.utc)


# --- Semester Schemas ---


class SemesterCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    start_date: date
    end_date: date
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _clean_required_text(value, "Semester name")

    @model_validator(mode="after")
    def validate_dates(self):
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date.")
        return self


class SemesterUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    start_date: date | None = None
    end_date: date | None = None
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("Semester name cannot be null.")
        return _clean_required_text(value, "Semester name")

    @model_validator(mode="after")
    def reject_null_required_fields(self):
        for field_name in ("start_date", "end_date", "is_active"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class SemesterOut(BaseModel):
    id: int
    name: str
    start_date: date
    end_date: date
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# --- Course Schemas ---


class CourseCreate(BaseModel):
    semester_id: int = Field(gt=0)
    code: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=160)
    color_hex: str = "#2563eb"
    credits: int = Field(default=3, ge=1, le=10)
    difficulty_level: int = Field(default=3, ge=1, le=5)

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        return _clean_required_text(value, "Course code")

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        return _clean_required_text(value, "Course title")

    @field_validator("color_hex")
    @classmethod
    def validate_color(cls, value: str) -> str:
        cleaned = value.strip()
        if not HEX_COLOR_RE.match(cleaned):
            raise ValueError("color_hex must be a 6-digit hex color like #2563eb.")
        return cleaned.lower()


class CourseUpdate(BaseModel):
    semester_id: int | None = Field(default=None, gt=0)
    code: str | None = Field(default=None, min_length=1, max_length=32)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    color_hex: str | None = None
    credits: int | None = Field(default=None, ge=1, le=10)
    difficulty_level: int | None = Field(default=None, ge=1, le=5)

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("Course code cannot be null.")
        return _clean_required_text(value, "Course code")

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("Course title cannot be null.")
        return _clean_required_text(value, "Course title")

    @field_validator("color_hex")
    @classmethod
    def validate_color(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("color_hex cannot be null.")
        cleaned = value.strip()
        if not HEX_COLOR_RE.match(cleaned):
            raise ValueError("color_hex must be a 6-digit hex color like #2563eb.")
        return cleaned.lower()

    @model_validator(mode="after")
    def reject_null_required_fields(self):
        for field_name in ("semester_id", "credits", "difficulty_level"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


# --- Syllabus Topic Schemas ---


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _clean_subtopics(value: list[str] | None) -> list[str] | None:
    if value is None:
        return None
    if len(value) > 15:
        raise ValueError("A topic can have at most 15 subtopics.")
    cleaned_items: list[str] = []
    for item in value:
        cleaned = item.strip()
        if not cleaned:
            continue
        if len(cleaned) > 120:
            raise ValueError("Each subtopic must be at most 120 characters.")
        cleaned_items.append(cleaned)
    return cleaned_items or None


class TopicCreate(BaseModel):
    unit_name: str | None = Field(default=None, max_length=160)
    chapter_name: str | None = Field(default=None, max_length=160)
    title: str = Field(min_length=1, max_length=200)
    subtopics: list[str] | None = None
    week_number: int | None = Field(default=None, ge=1, le=52)
    page_reference: str | None = Field(default=None, max_length=40)
    order_index: int = Field(default=0, ge=0)
    is_completed: bool = False

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        return _clean_required_text(value, "Topic title")

    @field_validator("unit_name", "chapter_name", "page_reference")
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("subtopics")
    @classmethod
    def validate_subtopics(cls, value: list[str] | None) -> list[str] | None:
        return _clean_subtopics(value)


class TopicUpdate(BaseModel):
    unit_name: str | None = Field(default=None, max_length=160)
    chapter_name: str | None = Field(default=None, max_length=160)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    subtopics: list[str] | None = None
    week_number: int | None = Field(default=None, ge=1, le=52)
    page_reference: str | None = Field(default=None, max_length=40)
    order_index: int | None = Field(default=None, ge=0)
    is_completed: bool | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("Topic title cannot be null.")
        return _clean_required_text(value, "Topic title")

    @field_validator("unit_name", "chapter_name", "page_reference")
    @classmethod
    def normalize_optional_fields(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @field_validator("subtopics")
    @classmethod
    def validate_subtopics(cls, value: list[str] | None) -> list[str] | None:
        return _clean_subtopics(value)

    @model_validator(mode="after")
    def reject_null_required_fields(self):
        for field_name in ("order_index", "is_completed"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class TopicOut(BaseModel):
    id: int
    course_id: int
    unit_name: str | None = None
    chapter_name: str | None
    title: str
    subtopics: list[str] | None = None
    week_number: int | None
    page_reference: str | None = None
    order_index: int
    is_completed: bool
    import_id: int | None = None

    model_config = ConfigDict(from_attributes=True)


# --- Academic Task Schemas ---


class TaskCreate(BaseModel):
    course_id: int = Field(gt=0)
    topic_id: int | None = Field(default=None, gt=0)
    title: str = Field(min_length=1, max_length=200)
    task_type: TaskType = "ASSIGNMENT"
    due_date: datetime
    estimated_minutes: int = Field(default=60, ge=15, le=6000)
    weight_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    difficulty_override: int | None = Field(default=None, ge=1, le=5)
    status: TaskStatus = "TODO"

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        return _clean_required_text(value, "Task title")

    @field_validator("due_date")
    @classmethod
    def validate_due_date(cls, value: datetime) -> datetime:
        return _normalize_utc_datetime(value)


class TaskUpdate(BaseModel):
    course_id: int | None = Field(default=None, gt=0)
    topic_id: int | None = Field(default=None, gt=0)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    task_type: TaskType | None = None
    due_date: datetime | None = None
    estimated_minutes: int | None = Field(default=None, ge=15, le=6000)
    weight_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    difficulty_override: int | None = Field(default=None, ge=1, le=5)
    status: TaskStatus | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            raise ValueError("Task title cannot be null.")
        return _clean_required_text(value, "Task title")

    @field_validator("due_date")
    @classmethod
    def validate_due_date(cls, value: datetime | None) -> datetime | None:
        if value is None:
            raise ValueError("due_date cannot be null.")
        return _normalize_utc_datetime(value)

    @model_validator(mode="after")
    def reject_null_required_fields(self):
        for field_name in (
            "course_id",
            "task_type",
            "estimated_minutes",
            "weight_percent",
            "status",
        ):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class TaskOut(BaseModel):
    id: int
    course_id: int
    topic_id: int | None
    title: str
    task_type: str
    due_date: datetime
    estimated_minutes: int
    weight_percent: float
    difficulty_override: int | None
    status: str
    created_at: datetime
    course_code: str | None = None
    course_title: str | None = None
    course_color_hex: str | None = None
    # Derived study-session rollups (read-only; never persisted):
    # - completed_minutes: finished StudySession minutes (status == "COMPLETED")
    # - planned_minutes: upcoming/in-progress PLANNED coverage (scheduled_end > now_utc)
    # - remaining_minutes: max(0, estimated_minutes - completed_minutes) when open, else 0
    # - coverage_percent: (completed_minutes + planned_minutes) / estimated_minutes * 100 (capped at 100.0)
    completed_minutes: int = 0
    planned_minutes: int = 0
    remaining_minutes: int = 0
    coverage_percent: float = 0.0

    model_config = ConfigDict(from_attributes=True)


class CourseOut(BaseModel):
    id: int
    semester_id: int
    code: str
    title: str
    color_hex: str
    credits: int
    difficulty_level: int
    created_at: datetime
    task_count: int = 0
    completed_task_count: int = 0
    topic_count: int = 0
    completed_topic_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class CourseDetailOut(CourseOut):
    topics: list[TopicOut] = []
    tasks: list[TaskOut] = []
