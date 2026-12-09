"""Database models (PostgreSQL in production, SQLite in tests)."""
import secrets
from datetime import datetime

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

# No 0/O/1/I/L: codes are typed by children from a sheet of paper.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def utcnow():
    return datetime.utcnow()


def random_code(length=6):
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


# ------------------------------------------------------------------ reference: regions, districts, schools

class Region(db.Model):
    __tablename__ = "regions"

    id = db.Column(db.Integer, primary_key=True)
    name_ru = db.Column(db.String(200), nullable=False, unique=True)
    name_kk = db.Column(db.String(200))
    districts = db.relationship("District", backref="region", lazy="select", order_by="District.name_ru")


class District(db.Model):
    __tablename__ = "districts"
    __table_args__ = (db.UniqueConstraint("region_id", "name_ru", name="uq_district_region_name"),)

    id = db.Column(db.Integer, primary_key=True)
    region_id = db.Column(db.Integer, db.ForeignKey("regions.id"), nullable=False, index=True)
    name_ru = db.Column(db.String(200), nullable=False)
    name_kk = db.Column(db.String(200))
    schools = db.relationship("School", backref="district", lazy="select", order_by="School.name_ru")


class School(db.Model):
    __tablename__ = "schools"
    __table_args__ = (db.UniqueConstraint("district_id", "name_ru", name="uq_school_district_name"),)

    id = db.Column(db.Integer, primary_key=True)
    district_id = db.Column(db.Integer, db.ForeignKey("districts.id"), nullable=False, index=True)
    name_ru = db.Column(db.String(250), nullable=False)
    name_kk = db.Column(db.String(250))
    institution_type = db.Column(db.String(20), nullable=False, default="school", index=True)  # school | college | university
    is_demo = db.Column(db.Boolean, nullable=False, default=False)  # DEMO-запись, не официальный список
    is_active = db.Column(db.Boolean, nullable=False, default=True)


# ------------------------------------------------------------------ students and progress

class Student(db.Model):
    """One row = one unique participant (schoolchild or college/university student)."""

    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True)
    resume_code = db.Column(db.String(12), unique=True, nullable=False, index=True)
    first_name = db.Column(db.String(50), nullable=False)
    last_name = db.Column(db.String(50), nullable=False)
    school_id = db.Column(db.Integer, db.ForeignKey("schools.id"), nullable=False, index=True)
    student_category = db.Column(db.String(20), nullable=False, default="school", index=True)  # school | college | university
    grade = db.Column(db.Integer, nullable=False)  # 5-11 класс или 1-4 курс
    language = db.Column(db.String(2), nullable=False, default="ru")
    current_module = db.Column(db.String(8), nullable=False, default="m1")
    consent_version = db.Column(db.String(20), nullable=False)
    consent_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_seen_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    school = db.relationship("School", lazy="joined")
    progress = db.relationship("ModuleProgress", backref="student", lazy="dynamic", cascade="all, delete-orphan")
    attempts = db.relationship("QuizAttempt", backref="student", lazy="dynamic", cascade="all, delete-orphan")
    certificate = db.relationship("Certificate", backref="student", uselist=False, cascade="all, delete-orphan")

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def category_label_ru(self):
        return {"school": "Школьник", "college": "Колледж", "university": "Вуз"}.get(self.student_category, "Школьник")


class ModuleProgress(db.Model):
    """Learning progress of one student in one module (also stores the resume point)."""

    __tablename__ = "module_progress"
    __table_args__ = (db.UniqueConstraint("student_id", "module_id", name="uq_progress_student_module"),)

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    module_id = db.Column(db.String(8), nullable=False)
    current_scene_index = db.Column(db.Integer, nullable=False, default=0)
    started_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    learning_completed_at = db.Column(db.DateTime)
    quiz_passed_at = db.Column(db.DateTime)
    best_score = db.Column(db.Float)
    best_percent = db.Column(db.Integer)
    quiz_draft = db.Column(db.JSON)  # unsent answers, restored when the quiz page is reopened
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    @property
    def learning_completed(self):
        return self.learning_completed_at is not None

    @property
    def quiz_passed(self):
        return self.quiz_passed_at is not None


class SceneView(db.Model):
    """A scene the student has seen; for interactive scenes also the action result."""

    __tablename__ = "scene_views"
    __table_args__ = (db.UniqueConstraint("student_id", "scene_id", name="uq_view_student_scene"),)

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    module_id = db.Column(db.String(8), nullable=False, index=True)
    scene_id = db.Column(db.String(24), nullable=False)
    viewed_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    interaction_done = db.Column(db.Boolean, nullable=False, default=False)
    interaction_answer = db.Column(db.JSON)
    interaction_correct = db.Column(db.Boolean)


class QuizAttempt(db.Model):
    """One submitted test. Many attempts can belong to one student."""

    __tablename__ = "quiz_attempts"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), nullable=False, index=True)
    module_id = db.Column(db.String(8), nullable=False, index=True)
    score = db.Column(db.Float, nullable=False)
    max_score = db.Column(db.Float, nullable=False)
    percent = db.Column(db.Integer, nullable=False)
    passed = db.Column(db.Boolean, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    answers = db.relationship("QuizAnswer", backref="attempt", lazy="select", cascade="all, delete-orphan",
                              order_by="QuizAnswer.position")


class QuizAnswer(db.Model):
    __tablename__ = "quiz_answers"

    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey("quiz_attempts.id", ondelete="CASCADE"), nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False)
    question_id = db.Column(db.String(24), nullable=False, index=True)
    answer = db.Column(db.JSON)
    is_correct = db.Column(db.Boolean, nullable=False)
    points = db.Column(db.Float, nullable=False)
    max_points = db.Column(db.Float, nullable=False)


class Certificate(db.Model):
    __tablename__ = "certificates"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id", ondelete="CASCADE"), nullable=False, unique=True)
    code = db.Column(db.String(24), unique=True, nullable=False, index=True)  # CSA-2026-1A2B3C4D
    total_score = db.Column(db.Float, nullable=False)
    max_score = db.Column(db.Float, nullable=False)
    issued_at = db.Column(db.DateTime, nullable=False, default=utcnow)


# ------------------------------------------------------------------ administrators

class Role(db.Model):
    __tablename__ = "roles"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(30), nullable=False, unique=True)  # superadmin | analyst | editor
    description = db.Column(db.String(200))


class Admin(db.Model):
    __tablename__ = "admins"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(60), nullable=False, unique=True)
    password_hash = db.Column(db.String(300), nullable=False)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_login = db.Column(db.DateTime)

    role = db.relationship("Role", lazy="joined")


class AuditLog(db.Model):
    """Admin logins, failed logins, data changes and exports."""

    __tablename__ = "audit_log"

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), index=True)
    action = db.Column(db.String(60), nullable=False)
    details = db.Column(db.String(500), default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    admin = db.relationship("Admin", lazy="joined")