"""CYBER SAFE AKTOBE — server logic.

Learning-first flow: every module = LEARNING (scenes from game_content.json) -> QUIZ (graded on the server).
All scene content lives in game_content.json; this file only knows the generic scene engine rules.
Also here: school/college/university directory, role-based admin panel with audit log, Excel export, PDF certificates with QR.
"""
import csv
import io
import json
import os
import re
import secrets
from datetime import datetime
from functools import wraps

import click
import qrcode
from flask import (Flask, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   send_file, session, url_for)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from config import DEV_SECRET, Config
from models import (Admin, AuditLog, Certificate, District, ModuleProgress, QuizAnswer, QuizAttempt, Region,
                    Role, SceneView, School, Student, db, random_code, utcnow)




SCENE_TYPES = {
    "character", "phone_call", "sms", "messenger", "website", "bank_screen",
    "suspicious_link", "warning", "explanation", "choice", "conclusion",
}
INTERACTION_KINDS = {"choice", "tap", "find"}
QUESTION_TYPES = {"single", "multiple", "chat_analysis", "find_suspicious", "situation"}
SINGLE_ANSWER_TYPES = {"single", "situation"}
MASCOT_STATES = {"idle", "greeting", "talking", "thinking", "warning", "success"}
SCHOOL_GRADES = list(range(5, 12))
STUDENT_COURSES = list(range(1, 5))
GRADES = SCHOOL_GRADES
CATEGORIES = {"school", "college", "university"}
NAME_RE = re.compile(r"^[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі'’ -]{2,50}$")
CERT_RE = re.compile(r"^CSA-\d{4}-[0-9A-F]{8}$")

# Admin roles -> permissions ("*" = everything).
PERMS = {
    "superadmin": {"*"},
    "analyst": {"dashboard", "registrations", "attempts", "statistics", "export"},
    "editor": {"dashboard", "schools", "content"},
}

csrf = CSRFProtect()
limiter = Limiter(key_func=get_remote_address, default_limits=[])


# --------------------------------------------------------------------------------------------
# Content
# --------------------------------------------------------------------------------------------

class ContentError(ValueError):
    pass


def validate_content(content):
    """Raise ContentError with every problem found, so broken JSON never reaches students."""
    errors = []
    langs = content.get("languages", ["ru", "kk"])

    def need_l(obj, where):
        if not isinstance(obj, dict) or any(not str(obj.get(lang, "")).strip() for lang in langs):
            errors.append(f"{where}: needs non-empty text for {langs}")

    seen_scene_ids, seen_question_ids = set(), set()
    modules = content.get("modules") or []
    if not modules:
        errors.append("no modules")
    for mi, module in enumerate(modules, start=1):
        mid = module.get("id")
        if module.get("number") != mi:
            errors.append(f"{mid}: number must be {mi}")
        need_l(module.get("title"), f"{mid}.title")
        need_l(module.get("story_intro"), f"{mid}.story_intro")
        scenes = module.get("scenes") or []
        if not scenes:
            errors.append(f"{mid}: no scenes")
        for si, scene in enumerate(scenes, start=1):
            sid = scene.get("id", f"{mid}#{si}")
            where = f"scene {sid}"
            if sid in seen_scene_ids:
                errors.append(f"{where}: duplicate id")
            seen_scene_ids.add(sid)
            if sid != f"{mid}_s{si:02d}":
                errors.append(f"{where}: id must be {mid}_s{si:02d}")
            if scene.get("number") != si:
                errors.append(f"{where}: number must be {si}")
            if scene.get("type") not in SCENE_TYPES:
                errors.append(f"{where}: unknown type {scene.get('type')}")
            need_l(scene.get("text"), f"{where}.text")
            if not scene.get("image"):
                errors.append(f"{where}: image missing")
            audio = scene.get("audio") or {}
            for lang in langs:
                expected = f"audio/{sid}_{lang}.mp3"
                if audio.get(lang) != expected:
                    errors.append(f"{where}: audio.{lang} must be {expected}")
            subs = scene.get("subtitles") or {}
            for lang in langs:
                parts = subs.get(lang)
                if not parts or not isinstance(parts, list):
                    errors.append(f"{where}: subtitles.{lang} missing")
                elif " ".join(parts) != (scene.get("text") or {}).get(lang):
                    errors.append(f"{where}: subtitles.{lang} do not add up to text")
            if not isinstance(scene.get("transition"), dict) or "effect" not in scene["transition"]:
                errors.append(f"{where}: transition missing")
            if (scene.get("mascot") or {}).get("state") not in MASCOT_STATES:
                errors.append(f"{where}: mascot.state invalid")
            if scene.get("audio_trigger", "enter") not in ("enter", "after_action"):
                errors.append(f"{where}: audio_trigger invalid")
            inter = scene.get("interaction")
            if scene.get("type") in ("choice", "suspicious_link") and not inter:
                errors.append(f"{where}: {scene.get('type')} scene needs an interaction")
            if scene.get("audio_trigger") == "after_action" and not inter:
                errors.append(f"{where}: after_action audio needs an interaction")
            if inter:
                kind = inter.get("kind")
                if kind not in INTERACTION_KINDS:
                    errors.append(f"{where}: interaction.kind invalid")
                need_l(inter.get("prompt"), f"{where}.interaction.prompt")
                if kind == "choice":
                    opts = inter.get("options") or []
                    if len(opts) < 2 or sum(1 for o in opts if o.get("correct")) != 1:
                        errors.append(f"{where}: choice needs 2+ options and exactly one correct")
                    need_l(inter.get("explanation"), f"{where}.interaction.explanation")
                    ea = inter.get("explanation_audio") or {}
                    for lang in langs:
                        if ea.get(lang) != f"audio/{sid}_explain_{lang}.mp3":
                            errors.append(f"{where}: explanation_audio.{lang} must be audio/{sid}_explain_{lang}.mp3")
                elif kind == "find":
                    items = inter.get("items") or []
                    if len(items) < 3 or not any(i.get("correct") for i in items) or all(i.get("correct") for i in items):
                        errors.append(f"{where}: find needs 3+ items, some correct and some not")
                elif kind == "tap":
                    need_l(inter.get("button"), f"{where}.interaction.button")
                    need_l(inter.get("explanation"), f"{where}.interaction.explanation")
        quiz = module.get("quiz") or {}
        questions = quiz.get("questions") or []
        if len(questions) < 5:
            errors.append(f"{mid}: quiz needs at least 5 questions")
        for q in questions:
            qid = q.get("id")
            where = f"question {qid}"
            if qid in seen_question_ids:
                errors.append(f"{where}: duplicate id")
            seen_question_ids.add(qid)
            if q.get("type") not in QUESTION_TYPES:
                errors.append(f"{where}: unknown type")
            need_l(q.get("prompt"), f"{where}.prompt")
            need_l(q.get("explanation"), f"{where}.explanation")
            opts = q.get("options") or []
            ids = [o.get("id") for o in opts]
            if len(ids) != len(set(ids)) or len(opts) < 2:
                errors.append(f"{where}: options need unique ids")
            n_correct = sum(1 for o in opts if o.get("correct"))
            if q.get("type") in SINGLE_ANSWER_TYPES and n_correct != 1:
                errors.append(f"{where}: needs exactly one correct option")
            if q.get("type") not in SINGLE_ANSWER_TYPES and not (1 <= n_correct < len(opts)):
                errors.append(f"{where}: needs some (not all) correct options")
            if not isinstance(q.get("points"), (int, float)) or q["points"] <= 0:
                errors.append(f"{where}: points must be positive")
        for band in ("high", "mid", "low"):
            need_l((quiz.get("recommendations") or {}).get(band), f"{mid}.quiz.recommendations.{band}")
    if errors:
        raise ContentError("game_content.json is invalid:\n- " + "\n- ".join(errors))
    return True


class Content:
    """game_content.json loaded once and indexed for quick lookups."""

    def __init__(self, path, static_folder):
        with open(path, encoding="utf-8") as fh:
            self.raw = json.load(fh)
        validate_content(self.raw)
        self.static_folder = static_folder
        self.modules = self.raw["modules"]
        self.module_by_id = {m["id"]: m for m in self.modules}
        self.question_by_id = {q["id"]: q for m in self.modules for q in m["quiz"]["questions"]}
        self.ui = self.raw["ui"]
        self.speakers = self.raw["speakers"]
        self.characters = self.raw["characters"]
        self._audio_exists = {}

    def module(self, module_id):
        module = self.module_by_id.get(module_id)
        if module is None:
            abort(404)
        return module

    def scene(self, module, scene_id):
        for index, scene in enumerate(module["scenes"]):
            if scene["id"] == scene_id:
                return index, scene
        abort(404)

    def audio_available(self, rel_path):
        """Audio files come from tools/import_aldanba.py; the game still works without them."""
        if rel_path not in self._audio_exists:
            self._audio_exists[rel_path] = os.path.isfile(os.path.join(self.static_folder, rel_path))
        return self._audio_exists[rel_path]

    def max_score(self, module):
        return float(sum(q["points"] for q in module["quiz"]["questions"]))


SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")


def split_sentences(text):
    return [p for p in SENTENCE_RE.split(text.strip()) if p]


# --------------------------------------------------------------------------------------------
# App factory
# --------------------------------------------------------------------------------------------

def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    if app.config["SECRET_KEY"] == DEV_SECRET and not app.config.get("TESTING"):
        app.logger.warning("SECRET_KEY is not set: using an insecure development key. Set it in .env!")
    db.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    app.content = Content(app.config["CONTENT_PATH"], app.static_folder)

    with app.app_context():
        bootstrap_database()

    register_helpers(app)
    register_pages(app)
    register_api(app)
    register_admin(app)
    register_cli(app)
    return app


# --------------------------------------------------------------------------------------------
# Reference data (idempotent) and first administrator
# --------------------------------------------------------------------------------------------

REGION = ("Актюбинская область", "Ақтөбе облысы")
DISTRICTS = [
    ("г. Актобе", "Ақтөбе қ."), ("Айтекебийский район", "Әйтеке би ауданы"), ("Алгинский район", "Алға ауданы"),
    ("Байганинский район", "Байғанин ауданы"), ("Иргизский район", "Ырғыз ауданы"),
    ("Каргалинский район", "Қарғалы ауданы"), ("Кобдинский район", "Қобда ауданы"),
    ("Мартукский район", "Мәртөк ауданы"), ("Мугалжарский район", "Мұғалжар ауданы"),
    ("Темирский район", "Темір ауданы"), ("Уилский район", "Ойыл ауданы"),
    ("Хромтауский район", "Хромтау ауданы"), ("Шалкарский район", "Шалқар ауданы"),
]
ROLES = (("superadmin", "Полный доступ"), ("analyst", "Статистика и экспорт"), ("editor", "Школы и контент"))

AKTOBE_COLLEGES = [
    ("Актюбинский высший политехнический колледж", "Ақтөбе жоғары политехникалық колледжі"),
    ("Актюбинский гуманитарный колледж", "Ақтөбе гуманитарлық колледжі"),
    ("Актюбинский высший медицинский колледж им. М. Маметовой", "М. Мәметова атындағы Ақтөбе жоғары медициналық колледжі"),
    ("Высший колледж им. К. Жубанова", "Қ. Жұбанов атындағы жоғары колледж"),
    ("Актюбинский колледж транспорта, связи и новых технологий", "Ақтөбе көлік, байланыс және жаңа технологиялар колледжі"),
    ("Актюбинский колледж сервиса", "Ақтөбе сервис колледжі"),
    ("Актюбинский строительно-монтажный колледж", "Ақтөбе құрылыс-монтаж колледжі"),
    ("Актюбинский индустриально-профессиональный колледж", "Ақтөбе индустриалды-кәсіптік колледжі"),
    ("Актюбинский музыкальный колледж им. А. Жубанова", "А. Жұбанов атындағы Ақтөбе музыкалық колледжі"),
    ("Колледж экономики, статистики и информатики", "Экономика, статистика және информатика колледжі"),
]

AKTOBE_UNIVERSITIES = [
    ("Актюбинский региональный университет им. К. Жубанова", "Қ. Жұбанов атындағы Ақтөбе өңірлік университеті"),
    ("Западно-Казахстанский медицинский университет им. Марата Оспанова", "Марат Оспанов атындағы Батыс Қазақстан медицина университеті"),
    ("Актюбинский университет им. С. Баишева", "С. Бәйішев атындағы Ақтөбе университеті"),
    ("Казахско-Русский Международный университет (КРМУ)", "Қазақ-Орыс Халықаралық университеті (ҚОХУ)"),
    ("Военный институт Сил воздушной обороны им. Т. Бегельдинова", "Т. Бигелдинов атындағы Әуе қорғанысы күштерінің әскери институты"),
]


def seed_reference():
    """Roles, districts of Aktobe region, colleges/universities and DEMO schools. Safe to run many times."""
    for name, desc in ROLES:
        if not Role.query.filter_by(name=name).first():
            db.session.add(Role(name=name, description=desc))
    if not Region.query.first():
        region = Region(name_ru=REGION[0], name_kk=REGION[1])
        db.session.add(region)
        db.session.flush()
        for ru, kk in DISTRICTS:
            d = District(region_id=region.id, name_ru=ru, name_kk=kk)
            db.session.add(d)
            db.session.flush()
            for n in (1, 2):
                db.session.add(School(
                    district_id=d.id,
                    name_ru=f"DEMO Школа №{n} ({ru})",
                    name_kk=f"DEMO №{n} мектеп ({kk})",
                    institution_type="school",
                    is_demo=True,
                ))
            if ru == "г. Актобе":
                for c_ru, c_kk in AKTOBE_COLLEGES:
                    db.session.add(School(district_id=d.id, name_ru=c_ru, name_kk=c_kk, institution_type="college"))
                for u_ru, u_kk in AKTOBE_UNIVERSITIES:
                    db.session.add(School(district_id=d.id, name_ru=u_ru, name_kk=u_kk, institution_type="university"))
    db.session.commit()


def create_admin_account(username, password, role_name):
    if len(password) < 10:
        raise click.ClickException("Пароль должен содержать не менее 10 символов.")
    role = Role.query.filter_by(name=role_name).first()
    if not role:
        raise click.ClickException("Роль должна быть: superadmin, analyst или editor.")
    if Admin.query.filter_by(username=username).first():
        raise click.ClickException("Такой администратор уже существует.")
    admin = Admin(username=username, password_hash=generate_password_hash(password), role_id=role.id)
    db.session.add(admin)
    db.session.commit()
    return admin


def bootstrap_database():
    """Create tables and reference data; create the first superadmin from .env if there is none."""
    try:
        db.create_all()
        seed_reference()
        user, pwd = os.environ.get("ADMIN_USERNAME"), os.environ.get("ADMIN_PASSWORD")
        if user and pwd and len(pwd) >= 10 and not Admin.query.first():
            create_admin_account(user, pwd, "superadmin")
    except IntegrityError:
        # Several gunicorn workers may start at once: another one already did the work.
        db.session.rollback()


def register_cli(app):
    @app.cli.command("init-db")
    def init_db_command():
        """Create tables, roles, districts, institutions and the first admin from .env."""
        bootstrap_database()
        if not Admin.query.first():
            click.echo("Администраторов нет: задайте ADMIN_USERNAME/ADMIN_PASSWORD (от 10 символов) "
                       "или выполните: flask --app app create-admin ИМЯ superadmin")
        click.echo("База данных готова.")

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.argument("role", default="analyst")
    @click.password_option()
    def create_admin_command(username, role, password):
        """Create an administrator: flask --app app create-admin NAME ROLE."""
        create_admin_account(username, password, role)
        click.echo("Администратор создан.")


# --------------------------------------------------------------------------------------------
# Helpers: language, current student, progress
# --------------------------------------------------------------------------------------------

def content():
    return current_app.content


def get_lang():
    lang = session.get("lang")
    if lang not in current_app.config["LANGUAGES"]:
        lang = current_app.config["DEFAULT_LANG"]
    return lang


def tr(key):
    ui = content().ui
    return ui.get(get_lang(), {}).get(key) or ui["ru"].get(key) or key


def loc(obj):
    """Pick the current language from a {"ru": ..., "kk": ...} dict."""
    if isinstance(obj, dict):
        return obj.get(get_lang()) or obj.get("ru") or ""
    return obj or ""


def place_name(obj):
    """Region / district / school name in the current language."""
    if obj is None:
        return ""
    return (obj.name_kk if get_lang() == "kk" else None) or obj.name_ru


def current_student():
    if "student" not in g:
        sid = session.get("student_id")
        g.student = db.session.get(Student, sid) if sid else None
    return g.student


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_student() is None:
            if request.path.startswith("/api/"):
                return jsonify(error="auth"), 401
            return redirect(url_for("index"))
        return view(*args, **kwargs)
    return wrapper


def api_post(view):
    """JSON POST endpoints: require the custom header fetch() sends (in addition to the CSRF token)."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if request.headers.get("X-Requested-With") != "fetch":
            return jsonify(error="bad request"), 400
        return view(*args, **kwargs)
    return wrapper


def safe_next(default_endpoint="index"):
    target = request.values.get("next", "")
    if target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for(default_endpoint)


def get_progress(student, module_id, create=False):
    progress = ModuleProgress.query.filter_by(student_id=student.id, module_id=module_id).first()
    if progress is None and create:
        progress = ModuleProgress(student_id=student.id, module_id=module_id)
        db.session.add(progress)
        db.session.flush()
    return progress


def module_unlocked(student, module):
    if module["number"] == 1:
        return True
    previous = content().modules[module["number"] - 2]
    prev_progress = get_progress(student, previous["id"])
    return bool(prev_progress and prev_progress.quiz_passed)


def scene_views(student, module_id):
    return {v.scene_id: v for v in SceneView.query.filter_by(student_id=student.id, module_id=module_id)}


def learning_requirements_met(module, views):
    for scene in module["scenes"]:
        view = views.get(scene["id"])
        if view is None:
            return False
        if scene.get("interaction") and not view.interaction_done:
            return False
    return True


def module_status(student, module):
    progress = get_progress(student, module["id"])
    unlocked = module_unlocked(student, module)
    viewed = SceneView.query.filter_by(student_id=student.id, module_id=module["id"]).count()
    attempts = QuizAttempt.query.filter_by(student_id=student.id, module_id=module["id"]).count()
    if not unlocked:
        state = "locked"
    elif progress and progress.quiz_passed:
        state = "completed"
    elif progress and progress.learning_completed:
        state = "quiz_ready"
    elif progress:
        state = "in_progress"
    else:
        state = "not_started"
    total = len(module["scenes"])
    return {
        "module": module,
        "state": state,
        "unlocked": unlocked,
        "progress": progress,
        "viewed": min(viewed, total),
        "total": total,
        "percent": int(round(100 * min(viewed, total) / total)),
        "attempts": attempts,
        "best_percent": progress.best_percent if progress else None,
    }


def register_helpers(app):
    @app.context_processor
    def inject():
        admin = g.get("admin")
        perms = PERMS.get(admin.role.name, set()) if admin else set()
        return {
            "t": tr,
            "L": loc,
            "N": place_name,
            "lang": get_lang(),
            "student": current_student(),
            "languages": app.config["LANGUAGES"],
            "admin": admin,
            "can": lambda p: "*" in perms or p in perms,
        }

    @app.before_request
    def touch_student():
        if request.endpoint in ("static", None):
            return
        student = current_student()
        if student is not None:
            now = datetime.utcnow()
            if (now - student.last_seen_at).total_seconds() > 300:
                student.last_seen_at = now
                db.session.commit()

    @app.after_request
    def security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; media-src 'self'; "
            "frame-ancestors 'none'; form-action 'self'; base-uri 'self'")
        if request.path.startswith(("/api/", "/admin", "/module/", "/certificate", "/dashboard")):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    def error_page(e):
        return render_template("error.html", code=e.code), e.code

    for code in (400, 403, 404, 413, 429):
        app.register_error_handler(code, error_page)


# --------------------------------------------------------------------------------------------
# Scene engine: what the browser may see, and how actions are evaluated
# --------------------------------------------------------------------------------------------

def audio_urls(paths):
    if not paths:
        return None
    out = {}
    for lang, rel in paths.items():
        out[lang] = url_for("static", filename=rel) if content().audio_available(rel) else None
    return out


def public_scene(scene, view):
    """Scene JSON for the browser. Correct answers and explanations stay on the server until the action."""
    inter = scene.get("interaction")
    done = bool(view and (view.interaction_done or not inter))
    hide_narration = scene.get("audio_trigger") == "after_action" and not (view and view.interaction_done)
    data = {
        "id": scene["id"],
        "number": scene["number"],
        "type": scene["type"],
        "speaker": scene.get("speaker", "narrator"),
        "image": url_for("static", filename=scene["image"]),
        "visual": scene.get("visual", {}),
        "mascot": scene.get("mascot", {"state": "idle"}),
        "transition": scene.get("transition", {}),
        "audio_trigger": scene.get("audio_trigger", "enter"),
        "viewed": view is not None,
        "done": done,
    }
    if not hide_narration:
        data["text"] = scene["text"]
        data["subtitles"] = scene["subtitles"]
        data["audio"] = audio_urls(scene["audio"])
    if inter:
        public_inter = {"kind": inter["kind"], "prompt": inter["prompt"]}
        if inter["kind"] == "choice":
            public_inter["options"] = [
                {"id": o["id"], "icon": o.get("icon", ""), "text": o["text"], "is_link": bool(o.get("is_link"))}
                for o in inter["options"]
            ]
        elif inter["kind"] == "find":
            public_inter["items"] = [{"id": i["id"], "icon": i.get("icon", ""), "text": i["text"]} for i in inter["items"]]
        elif inter["kind"] == "tap":
            public_inter["button"] = inter["button"]
        data["interaction"] = public_inter
        if view and view.interaction_done:
            data["result"] = interaction_result(scene, view.interaction_answer)
    return data


def interaction_result(scene, answer):
    inter = scene["interaction"]
    kind = inter["kind"]
    result = {"kind": kind, "answer": answer}
    if kind == "choice":
        correct_ids = [o["id"] for o in inter["options"] if o.get("correct")]
        result["correct"] = answer in correct_ids
        result["correct_ids"] = correct_ids
    elif kind == "find":
        correct_ids = [i["id"] for i in inter["items"] if i.get("correct")]
        chosen = set(answer or [])
        result["correct"] = chosen == set(correct_ids)
        result["correct_ids"] = correct_ids
    else:
        result["correct"] = None
    if inter.get("explanation"):
        result["explanation"] = inter["explanation"]
        result["explanation_subtitles"] = {k: split_sentences(v) for k, v in inter["explanation"].items()}
        result["explanation_audio"] = audio_urls(inter.get("explanation_audio"))
    if scene.get("audio_trigger") == "after_action":
        result["text"] = scene["text"]
        result["subtitles"] = scene["subtitles"]
        result["audio"] = audio_urls(scene["audio"])
    return result


def normalise_scene_answer(scene, raw):
    inter = scene["interaction"]
    if inter["kind"] == "choice":
        valid = {o["id"] for o in inter["options"]}
        return raw if isinstance(raw, str) and raw in valid else None
    if inter["kind"] == "find":
        valid = {i["id"] for i in inter["items"]}
        if not isinstance(raw, list):
            return None
        chosen = sorted({x for x in raw if isinstance(x, str) and x in valid})
        return chosen or None
    return "opened"


# --------------------------------------------------------------------------------------------
# Quiz grading (server side only)
# --------------------------------------------------------------------------------------------

def public_question(q):
    data = {k: v for k, v in q.items() if k not in ("options", "explanation", "recommendation")}
    data["options"] = [{k: v for k, v in o.items() if k != "correct"} for o in q["options"]]
    data["multi"] = q["type"] not in SINGLE_ANSWER_TYPES
    return data


def normalise_quiz_answer(q, raw):
    valid = {o["id"] for o in q["options"]}
    if q["type"] in SINGLE_ANSWER_TYPES:
        return raw if isinstance(raw, str) and raw in valid else None
    if not isinstance(raw, list):
        return None
    chosen = sorted({x for x in raw if isinstance(x, str) and x in valid})
    return chosen or None


def grade_question(q, answer):
    """Return (is_correct, points). Multi-select: full points only for an exact match,
    otherwise partial credit = points * max(0, right - wrong) / number_of_correct."""
    correct = {o["id"] for o in q["options"] if o.get("correct")}
    points = float(q["points"])
    if q["type"] in SINGLE_ANSWER_TYPES:
        ok = answer in correct
        return ok, points if ok else 0.0
    chosen = set(answer or [])
    if chosen == correct:
        return True, points
    hits, misses = len(chosen & correct), len(chosen - correct)
    return False, round(points * max(0, hits - misses) / len(correct), 2)


def recommendation_band(percent, pass_percent):
    if percent >= 90:
        return "high"
    if percent >= pass_percent:
        return "mid"
    return "low"


# --------------------------------------------------------------------------------------------
# Certificates: issue, PDF with QR, verification
# --------------------------------------------------------------------------------------------

def new_certificate_code():
    while True:
        code = f"CSA-{utcnow().year}-{secrets.token_hex(4).upper()}"
        if not Certificate.query.filter_by(code=code).first():
            return code


def maybe_issue_certificate(student):
    if student.certificate is not None:
        return student.certificate
    total, max_total = 0.0, 0.0
    for module in content().modules:
        progress = get_progress(student, module["id"])
        if not progress or not progress.quiz_passed:
            return None
        total += progress.best_score or 0
        max_total += content().max_score(module)
    cert = Certificate(student_id=student.id, code=new_certificate_code(), total_score=total, max_score=max_total)
    db.session.add(cert)
    return cert


def verify_url(code):
    base = current_app.config.get("BASE_URL") or request.host_url.rstrip("/")
    return f"{base}{url_for('verify_certificate', number=code)}"


def _find_static_file(rel_path):
    """Locate a static file, trying exact path then case-insensitive match (handles .SVG vs .svg)."""
    static_folder = current_app.static_folder
    candidate = os.path.join(static_folder, *rel_path.split("/"))
    if os.path.isfile(candidate):
        return candidate
    parts = rel_path.replace("\\", "/").split("/")
    dir_path = static_folder
    for part in parts[:-1]:
        if not os.path.isdir(dir_path):
            return None
        found = None
        try:
            for entry in os.listdir(dir_path):
                if entry.lower() == part.lower():
                    found = entry
                    break
        except OSError:
            return None
        if found is None:
            return None
        dir_path = os.path.join(dir_path, found)
    if not os.path.isdir(dir_path):
        return None
    target = parts[-1]
    try:
        for entry in os.listdir(dir_path):
            if entry.lower() == target.lower() and os.path.isfile(os.path.join(dir_path, entry)):
                return os.path.join(dir_path, entry)
    except OSError:
        return None
    return None


def build_certificate_pdf(cert):
    """Landscape A4 PDF via headless Chromium — pixel-perfect match to the on-screen certificate."""
    import base64
    import mimetypes
    import re
    from urllib.parse import unquote, urlparse
    from playwright.sync_api import sync_playwright

    if not CERT_RE.match(cert.code):
        abort(404)

    os.makedirs(current_app.config["CERT_DIR"], exist_ok=True)
    path = os.path.join(current_app.config["CERT_DIR"], f"{cert.code}.pdf")
    if os.path.exists(path):
        return path

    student = cert.student
    statuses = []
    for module in content().modules:
        progress = get_progress(student, module["id"])
        statuses.append({
            "module": module,
            "best_percent": progress.best_percent if progress else 0,
            "state": "completed" if (progress and progress.quiz_passed) else "pending",
        })

    qr_img = qrcode.make(verify_url(cert.code))
    qr_buf = io.BytesIO()
    qr_img.save(qr_buf, format="PNG")
    qr_data_uri = "data:image/png;base64," + base64.b64encode(qr_buf.getvalue()).decode("ascii")

    html_str = render_template(
        "certificate.html",
        cert=cert,
        student=student,
        statuses=statuses,
        is_pdf=True,
        qr_data_uri=qr_data_uri,
    )

    static_prefix = current_app.static_url_path.rstrip("/") + "/"

    def embed_img(match):
        attr, quote, raw_url = match.group(1), match.group(2), match.group(3)
        if raw_url.startswith("data:"):
            return match.group(0)
        clean_path = unquote(urlparse(raw_url).path)
        if not clean_path.startswith(static_prefix):
            return match.group(0)
        rel = clean_path[len(static_prefix):]
        file_path = _find_static_file(rel)
        if not file_path:
            current_app.logger.warning("Certificate PDF: image not found for %s", rel)
            return match.group(0)
        mime, _ = mimetypes.guess_type(file_path)
        if file_path.lower().endswith((".svg", ".svgz")):
            mime = "image/svg+xml"
        elif not mime:
            mime = "application/octet-stream"
        with open(file_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        return f'{attr}={quote}data:{mime};base64,{b64}{quote}'

    html_str = re.sub(r'(src)\s*=\s*(["\'])([^"\']+)\2', embed_img, html_str, flags=re.I)

    def inline_css(match):
        href = match.group(1)
        clean_path = unquote(urlparse(href).path)
        if not clean_path.startswith(static_prefix):
            return match.group(0)
        rel = clean_path[len(static_prefix):]
        css_path = _find_static_file(rel)
        if not css_path:
            return match.group(0)
        with open(css_path, "r", encoding="utf-8") as f:
            css_text = f.read()
        return f"<style>{css_text}</style>"

    html_str = re.sub(
        r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']([^"\']+)["\'][^>]*>',
        inline_css,
        html_str,
        flags=re.I,
    )

    html_str = re.sub(
        r"<head\b[^>]*>",
        r'\g<0><base href="http://local.app/">',
        html_str,
        count=1,
        flags=re.I,
    )

    def handle_route(route):
        url = route.request.url
        req_path = unquote(urlparse(url).path)
        if req_path.startswith(static_prefix):
            rel = req_path[len(static_prefix):]
            file_path = _find_static_file(rel)
            if file_path:
                route.fulfill(path=file_path)
                return
        if url.startswith("http://local.app"):
            route.abort()
        else:
            route.continue_()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1123, "height": 794})
        page.emulate_media(media="screen")
        page.route("**/*", handle_route)
        page.set_content(html_str, wait_until="networkidle")
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(400)
        page.pdf(
            path=path,
            format="A4",
            landscape=True,
            print_background=True,
            margin={"top": "0mm", "right": "0mm", "bottom": "0mm", "left": "0mm"},
            prefer_css_page_size=False,
        )
        browser.close()

    return path


# --------------------------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------------------------

def directory():
    """Regions, districts and active schools/colleges/universities for the registration form."""
    return {
        "regions": Region.query.order_by(Region.name_ru).all(),
        "districts": District.query.order_by(District.name_ru).all(),
        "schools": School.query.filter_by(is_active=True).order_by(School.name_ru).all(),
    }


def validate_registration(form):
    """Return (errors, school). Error keys are ui strings from game_content.json."""
    errors = []
    first, last = form.get("first_name", "").strip(), form.get("last_name", "").strip()
    if not (NAME_RE.match(first) and NAME_RE.match(last)):
        errors.append("err_name")

    category = form.get("student_category", "school")
    if category not in CATEGORIES:
        category = "school"

    allowed_grades = SCHOOL_GRADES if category == "school" else STUDENT_COURSES
    grade = form.get("grade", "")
    if not (grade.isdigit() and int(grade) in allowed_grades):
        errors.append("err_grade")

    sid = form.get("school_id", "")
    school = db.session.get(School, int(sid)) if sid.isdigit() and len(sid) < 10 else None
    if (school is None or not school.is_active
            or school.institution_type != category
            or str(school.district_id) != form.get("district_id")
            or str(school.district.region_id) != form.get("region_id")):
        errors.append("err_school")
        school = None

    if form.get("consent") != "on":
        errors.append("err_consent")
    return errors, school


def register_pages(app):
    def render_home(form=None, errors=None, status=200):
        return render_template("index.html", modules=content().modules, characters=content().characters,
                               grades=GRADES, form=form or {}, errors=errors or [], **directory()), status

    @app.route("/")
    def index():
        if current_student() is not None:
            return redirect(url_for("dashboard"))
        return render_home()

    @app.post("/register")
    @limiter.limit("10 per minute")
    def register():
        errors, school = validate_registration(request.form)
        if errors:
            return render_home(request.form, errors, 400)
        f = request.form
        category = f.get("student_category", "school")
        if category not in CATEGORIES:
            category = "school"
        code = random_code()
        while Student.query.filter_by(resume_code=code).first():
            code = random_code()
        student = Student(
            first_name=f["first_name"].strip(),
            last_name=f["last_name"].strip(),
            school_id=school.id,
            student_category=category,
            grade=int(f["grade"]),
            language=get_lang(),
            resume_code=code,
            consent_version=app.config["CONSENT_VERSION"],
        )
        db.session.add(student)
        db.session.commit()
        lang = get_lang()
        session.clear()
        session.permanent = True
        session["student_id"] = student.id
        session["lang"] = lang
        session["show_code"] = True
        return redirect(url_for("dashboard"))

    @app.post("/resume")
    @limiter.limit("10 per minute")
    def resume():
        code = re.sub(r"[^A-Z0-9]", "", request.form.get("code", "").upper())
        student = Student.query.filter_by(resume_code=code).first() if code else None
        if student is None:
            flash(tr("resume_error"), "error")
            return redirect(url_for("index"))
        session.clear()
        session.permanent = True
        session["student_id"] = student.id
        session["lang"] = student.language
        return redirect(url_for("dashboard"))

    @app.route("/logout")
    def logout():
        lang = get_lang()
        session.clear()
        session["lang"] = lang
        return redirect(url_for("index"))

    @app.route("/lang/<code>")
    def set_lang(code):
        if code in app.config["LANGUAGES"]:
            session["lang"] = code
            student = current_student()
            if student is not None:
                student.language = code
                db.session.commit()
        return redirect(safe_next())

    @app.route("/dashboard")
    @login_required
    def dashboard():
        student = current_student()
        statuses = [module_status(student, m) for m in content().modules]
        show_code = session.pop("show_code", False)
        resume_target = None
        for st in statuses:
            if st["state"] in ("in_progress", "not_started", "quiz_ready") and st["unlocked"]:
                resume_target = st
                break
        return render_template("dashboard.html", statuses=statuses, show_code=show_code,
                               resume_target=resume_target, certificate=student.certificate,
                               characters=content().characters)

    @app.route("/module/<module_id>/learn")
    @login_required
    def learn(module_id):
        student = current_student()
        module = content().module(module_id)
        if not module_unlocked(student, module):
            return redirect(url_for("dashboard"))
        get_progress(student, module_id, create=True)
        student.current_module = module_id
        db.session.commit()
        return render_template("lesson.html", module=module, characters=content().characters,
                               speakers=content().speakers)

    @app.route("/module/<module_id>/quiz")
    @login_required
    def quiz(module_id):
        student = current_student()
        module = content().module(module_id)
        progress = get_progress(student, module_id)
        if not module_unlocked(student, module) or not progress or not progress.learning_completed:
            return redirect(url_for("learn", module_id=module_id))
        return render_template("quiz.html", module=module)

    @app.route("/module/<module_id>/result/<int:attempt_id>")
    @login_required
    def result(module_id, attempt_id):
        student = current_student()
        module = content().module(module_id)
        attempt = db.session.get(QuizAttempt, attempt_id)
        if attempt is None or attempt.student_id != student.id or attempt.module_id != module_id:
            abort(404)
        questions = {q["id"]: q for q in module["quiz"]["questions"]}
        rows = []
        for ans in attempt.answers:
            q = questions.get(ans.question_id)
            if q is None:
                continue
            labels = {o["id"]: o["text"] for o in q["options"]}
            given = ans.answer if isinstance(ans.answer, list) else ([ans.answer] if ans.answer else [])
            rows.append({
                "q": q,
                "answer": ans,
                "given": [labels[i] for i in given if i in labels],
                "correct": [o["text"] for o in q["options"] if o.get("correct")],
                "partial": (not ans.is_correct) and ans.points > 0,
            })
        band = recommendation_band(attempt.percent, module["quiz"]["pass_percent"])
        next_module = None
        if attempt.passed and module["number"] < len(content().modules):
            next_module = content().modules[module["number"]]
        return render_template("result.html", module=module, attempt=attempt, rows=rows,
                               overall=module["quiz"]["recommendations"][band],
                               pass_percent=module["quiz"]["pass_percent"], next_module=next_module,
                               certificate=student.certificate)

    @app.route("/certificate")
    @login_required
    def certificate():
        student = current_student()
        statuses = [module_status(student, m) for m in content().modules]
        return render_template("certificate.html", cert=student.certificate, statuses=statuses)

    @app.route("/certificate/download")
    @login_required
    def certificate_download():
        cert = current_student().certificate
        if cert is None:
            return redirect(url_for("certificate"))
        path = build_certificate_pdf(cert)
        return send_file(path, mimetype="application/pdf", as_attachment=True, download_name=f"{cert.code}.pdf")

    @app.route("/certificate/qr.png")
    def certificate_qr():
        code = request.args.get("code", "")
        url = verify_url(code)
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=1,
        )
        qr.add_data(url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#071226", back_color="#ffffff")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return send_file(buf, mimetype="image/png")

    @app.route("/verify")
    @app.route("/verify/<number>")
    def verify_certificate(number=None):
        number = (number or request.args.get("number", "")).strip().upper()[:24]
        cert = Certificate.query.filter_by(code=number).first() if CERT_RE.match(number) else None
        holder = None
        if cert:
            s = cert.student
            holder = f"{s.first_name} {s.last_name[:1]}."  # surname shortened for privacy
        return render_template("verify.html", cert=cert, holder=holder, number=number, searched=bool(number))


# --------------------------------------------------------------------------------------------
# JSON API used by static/js/lesson.js and static/js/quiz.js
# --------------------------------------------------------------------------------------------

def register_api(app):
    @app.get("/api/module/<module_id>/lesson")
    @login_required
    def api_lesson(module_id):
        student = current_student()
        module = content().module(module_id)
        if not module_unlocked(student, module):
            return jsonify(error="locked"), 403
        progress = get_progress(student, module_id, create=True)
        db.session.commit()
        views = scene_views(student, module_id)
        scenes = [public_scene(s, views.get(s["id"])) for s in module["scenes"]]
        return jsonify(
            module={"id": module["id"], "number": module["number"], "title": module["title"],
                    "color": module["color"], "icon": module["icon"], "story_intro": module["story_intro"]},
            scenes=scenes,
            current_index=min(progress.current_scene_index, len(scenes) - 1),
            learning_completed=progress.learning_completed,
            speakers=content().speakers,
            characters={k: {"name": v["name"], "image": url_for("static", filename=v["image"])}
                        for k, v in content().characters.items()},
            ui=content().ui,
            lang=get_lang(),
            quiz_url=url_for("quiz", module_id=module_id),
            dashboard_url=url_for("dashboard"),
        )

    @app.post("/api/module/<module_id>/scene/<scene_id>/view")
    @login_required
    @api_post
    def api_view(module_id, scene_id):
        student = current_student()
        module = content().module(module_id)
        if not module_unlocked(student, module):
            return jsonify(error="locked"), 403
        index, scene = content().scene(module, scene_id)
        view = SceneView.query.filter_by(student_id=student.id, scene_id=scene_id).first()
        if view is None:
            view = SceneView(student_id=student.id, module_id=module_id, scene_id=scene_id)
            db.session.add(view)
        progress = get_progress(student, module_id, create=True)
        progress.current_scene_index = index
        db.session.commit()
        return jsonify(ok=True)

    @app.post("/api/module/<module_id>/scene/<scene_id>/interact")
    @login_required
    @api_post
    def api_interact(module_id, scene_id):
        student = current_student()
        module = content().module(module_id)
        if not module_unlocked(student, module):
            return jsonify(error="locked"), 403
        index, scene = content().scene(module, scene_id)
        if not scene.get("interaction"):
            return jsonify(error="no interaction"), 400
        payload = request.get_json(silent=True) or {}
        answer = normalise_scene_answer(scene, payload.get("answer"))
        if answer is None:
            return jsonify(error="answer"), 400
        view = SceneView.query.filter_by(student_id=student.id, scene_id=scene_id).first()
        if view is None:
            view = SceneView(student_id=student.id, module_id=module_id, scene_id=scene_id)
            db.session.add(view)
        result = interaction_result(scene, answer)
        view.interaction_done = True
        view.interaction_answer = answer
        view.interaction_correct = result["correct"]
        progress = get_progress(student, module_id, create=True)
        progress.current_scene_index = index
        db.session.commit()
        return jsonify(result)

    @app.post("/api/module/<module_id>/complete")
    @login_required
    @api_post
    def api_complete(module_id):
        student = current_student()
        module = content().module(module_id)
        progress = get_progress(student, module_id, create=True)
        if not learning_requirements_met(module, scene_views(student, module_id)):
            db.session.commit()
            return jsonify(ok=False, error="incomplete"), 409
        if progress.learning_completed_at is None:
            progress.learning_completed_at = datetime.utcnow()
        progress.current_scene_index = 0
        db.session.commit()
        return jsonify(ok=True, quiz_url=url_for("quiz", module_id=module_id))

    @app.get("/api/module/<module_id>/quiz")
    @login_required
    def api_quiz(module_id):
        student = current_student()
        module = content().module(module_id)
        progress = get_progress(student, module_id)
        if not module_unlocked(student, module) or not progress or not progress.learning_completed:
            return jsonify(error="learning_not_completed"), 403
        return jsonify(
            module={"id": module["id"], "number": module["number"], "title": module["title"], "color": module["color"]},
            questions=[public_question(q) for q in module["quiz"]["questions"]],
            draft=progress.quiz_draft or {},
            pass_percent=module["quiz"]["pass_percent"],
            ui=content().ui,
            lang=get_lang(),
        )

    @app.post("/api/module/<module_id>/quiz/draft")
    @login_required
    @api_post
    def api_quiz_draft(module_id):
        student = current_student()
        module = content().module(module_id)
        progress = get_progress(student, module_id)
        if not progress or not progress.learning_completed:
            return jsonify(error="learning_not_completed"), 403
        raw = (request.get_json(silent=True) or {}).get("answers") or {}
        clean = {}
        for q in module["quiz"]["questions"]:
            value = normalise_quiz_answer(q, raw.get(q["id"]))
            if value is not None:
                clean[q["id"]] = value
        progress.quiz_draft = clean
        db.session.commit()
        return jsonify(ok=True)

    @app.post("/api/module/<module_id>/quiz/submit")
    @limiter.limit("20 per minute")
    @login_required
    @api_post
    def api_quiz_submit(module_id):
        student = current_student()
        module = content().module(module_id)
        progress = get_progress(student, module_id)
        if not module_unlocked(student, module) or not progress or not progress.learning_completed:
            return jsonify(error="learning_not_completed"), 403
        raw = (request.get_json(silent=True) or {}).get("answers") or {}
        quiz_def = module["quiz"]
        attempt = QuizAttempt(student_id=student.id, module_id=module_id, score=0, max_score=0, percent=0, passed=False)
        total = max_total = 0.0
        for position, q in enumerate(quiz_def["questions"]):
            answer = normalise_quiz_answer(q, raw.get(q["id"]))
            ok, pts = grade_question(q, answer)
            total += pts
            max_total += q["points"]
            attempt.answers.append(QuizAnswer(position=position, question_id=q["id"], answer=answer,
                                              is_correct=ok, points=pts, max_points=q["points"]))
        attempt.score = round(total, 2)
        attempt.max_score = max_total
        attempt.percent = int(round(100 * total / max_total)) if max_total else 0
        attempt.passed = attempt.percent >= quiz_def["pass_percent"]
        db.session.add(attempt)
        if progress.best_score is None or attempt.score > progress.best_score:
            progress.best_score = attempt.score
            progress.best_percent = attempt.percent
        if attempt.passed and progress.quiz_passed_at is None:
            progress.quiz_passed_at = datetime.utcnow()
        progress.quiz_draft = None
        if attempt.passed and module["number"] < len(content().modules):
            student.current_module = content().modules[module["number"]]["id"]
        db.session.flush()
        maybe_issue_certificate(student)
        db.session.commit()
        return jsonify(ok=True, attempt_id=attempt.id, percent=attempt.percent, passed=attempt.passed,
                       result_url=url_for("result", module_id=module_id, attempt_id=attempt.id))

    @app.post("/api/lang")
    @api_post
    def api_lang():
        code = (request.get_json(silent=True) or {}).get("lang")
        if code not in app.config["LANGUAGES"]:
            return jsonify(error="lang"), 400
        session["lang"] = code
        student = current_student()
        if student is not None:
            student.language = code
            db.session.commit()
        return jsonify(ok=True)


# --------------------------------------------------------------------------------------------
# Admin panel: roles, audit log, statistics, schools, content, export
# --------------------------------------------------------------------------------------------

def current_admin():
    aid = session.get("admin_id")
    admin = db.session.get(Admin, aid) if aid else None
    return admin if admin and admin.is_active else None


def admin_required(perm):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            admin = current_admin()
            if admin is None:
                if request.path.endswith(".json"):
                    abort(403)
                return redirect(url_for("admin_login", next=request.path))
            perms = PERMS.get(admin.role.name, set())
            if "*" not in perms and perm not in perms:
                abort(403)
            g.admin = admin
            return fn(*args, **kwargs)
        return wrapper
    return deco


def audit(action, details=""):
    db.session.add(AuditLog(admin_id=g.admin.id if g.get("admin") else None, action=action,
                            details=(details or "")[:500]))


def clean_text(value, limit=200):
    return re.sub(r"\s+", " ", (value or "").strip())[:limit]


def safe_cell(value):
    """Excel must not treat user text as a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def student_rows():
    """One row per student with school, district and learning results (for statistics and export)."""
    rows = (db.session.query(Student, School, District)
            .join(School, Student.school_id == School.id)
            .join(District, School.district_id == District.id).all())
    passed = dict(db.session.query(ModuleProgress.student_id, func.count(ModuleProgress.id))
                  .filter(ModuleProgress.quiz_passed_at.isnot(None)).group_by(ModuleProgress.student_id).all())
    avg_best = dict(db.session.query(ModuleProgress.student_id, func.avg(ModuleProgress.best_percent))
                    .filter(ModuleProgress.best_percent.isnot(None)).group_by(ModuleProgress.student_id).all())
    certified = {c.student_id for c in Certificate.query.all()}
    out = []
    for s, school, district in rows:
        out.append({"student": s, "school": school, "district": district, "passed": passed.get(s.id, 0),
                    "avg_best": float(avg_best[s.id]) if s.id in avg_best else None,
                    "certified": s.id in certified})
    return out


def group_stats(rows, key):
    acc = {}
    for r in rows:
        name = key(r)
        a = acc.setdefault(name, {"students": 0, "tested": 0, "certified": 0, "sum": 0.0})
        a["students"] += 1
        if r["avg_best"] is not None:
            a["tested"] += 1
            a["sum"] += r["avg_best"]
        a["certified"] += r["certified"]
    return [{"name": str(k), "students": v["students"], "certified": v["certified"],
             "avg": round(v["sum"] / v["tested"]) if v["tested"] else 0}
            for k, v in sorted(acc.items(), key=lambda kv: (-kv[1]["students"], str(kv[0])))]


def collect_stats():
    stats = {
        "unique_students": Student.query.count(),
        "students_started": db.session.query(func.count(func.distinct(ModuleProgress.student_id))).scalar() or 0,
        "students_tested": db.session.query(func.count(func.distinct(QuizAttempt.student_id))).scalar() or 0,
        "quiz_attempts": QuizAttempt.query.count(),
        "certificates": Certificate.query.count(),
        "modules": [],
    }
    for module in content().modules:
        mid = module["id"]
        stats["modules"].append({
            "module": module,
            "students_started": ModuleProgress.query.filter_by(module_id=mid).count(),
            "learning_completed": ModuleProgress.query.filter(ModuleProgress.module_id == mid,
                                                              ModuleProgress.learning_completed_at.isnot(None)).count(),
            "students_tested": db.session.query(func.count(func.distinct(QuizAttempt.student_id)))
                                 .filter(QuizAttempt.module_id == mid).scalar() or 0,
            "attempts": QuizAttempt.query.filter_by(module_id=mid).count(),
            "students_passed": ModuleProgress.query.filter(ModuleProgress.module_id == mid,
                                                           ModuleProgress.quiz_passed_at.isnot(None)).count(),
            "avg_best_percent": round(float(db.session.query(func.avg(ModuleProgress.best_percent))
                                            .filter(ModuleProgress.module_id == mid,
                                                    ModuleProgress.best_percent.isnot(None)).scalar() or 0)),
        })
    return stats


def question_stats():
    """Share of fully correct answers per quiz question (all attempts)."""
    rows = (db.session.query(QuizAnswer.question_id, func.count(QuizAnswer.id),
                             func.sum(case((QuizAnswer.is_correct.is_(True), 1), else_=0)))
            .group_by(QuizAnswer.question_id).all())
    out = {}
    for qid, n, ok in rows:
        out[qid] = {"answers": n, "pct_correct": round(int(ok or 0) * 100 / n) if n else 0}
    return out


def chart(kind, label, items, value_key):
    return {"type": kind, "label": label, "labels": [i["name"] for i in items], "values": [i[value_key] for i in items]}


def register_admin(app):
    @app.route("/admin/login", methods=["GET", "POST"])
    @limiter.limit("5 per minute", methods=["POST"])
    def admin_login():
        if request.method == "POST":
            username = request.form.get("username", "").strip()[:60]
            admin = Admin.query.filter_by(username=username).first()
            ok = check_password_hash(admin.password_hash if admin else _dummy_hash(), request.form.get("password", ""))
            if admin and ok and admin.is_active:
                lang = get_lang()
                session.clear()
                session.permanent = True
                session["admin_id"] = admin.id
                session["lang"] = lang
                admin.last_login = utcnow()
                g.admin = admin
                audit("login")
                db.session.commit()
                target = request.args.get("next", "")
                return redirect(target if target.startswith("/admin") and "//" not in target else url_for("admin_dashboard"))
            db.session.add(AuditLog(action="login_failed", details=username))
            db.session.commit()
            flash("Неверный логин или пароль.", "error")
        return render_template("admin/login.html")

    @app.post("/admin/logout")
    @admin_required("dashboard")
    def admin_logout():
        audit("logout")
        db.session.commit()
        session.pop("admin_id", None)
        return redirect(url_for("admin_login"))

    @app.route("/admin")
    @admin_required("dashboard")
    def admin_dashboard():
        stats = collect_stats()
        rows = student_rows()
        districts = group_stats(rows, lambda r: r["district"].name_ru)
        grades = sorted(group_stats(rows, lambda r: r["student"].grade), key=lambda x: int(x["name"]))
        modules = [{"name": f"{m['module']['number']}. {m['module']['title']['ru']}", "avg": m["avg_best_percent"]}
                   for m in stats["modules"]]
        charts = {
            "districts": chart("bar", "Участники по районам", districts, "students"),
            "grades": chart("doughnut", "По классам / курсам", grades, "students"),
            "modules": chart("bar", "Средний лучший результат теста, %", modules, "avg"),
        }
        logs = []
        if "*" in PERMS.get(g.admin.role.name, set()):
            logs = AuditLog.query.order_by(AuditLog.id.desc()).limit(15).all()
        return render_template("admin/dashboard.html", stats=stats, charts=charts, logs=logs)

    @app.route("/admin/registrations")
    @admin_required("registrations")
    def admin_registrations():
        q = (db.session.query(Student, School, District)
             .join(School, Student.school_id == School.id)
             .join(District, School.district_id == District.id))
        search = request.args.get("q", "").strip()[:60]
        if search:
            like = f"%{search}%"
            q = q.filter(Student.first_name.ilike(like) | Student.last_name.ilike(like))
        district_id = request.args.get("district", type=int)
        if district_id:
            q = q.filter(District.id == district_id)
        page = q.order_by(Student.id.desc()).paginate(page=request.args.get("page", 1, type=int),
                                                      per_page=50, error_out=False)
        ids = [s.id for s, _, _ in page.items]
        passed = dict(db.session.query(ModuleProgress.student_id, func.count(ModuleProgress.id))
                      .filter(ModuleProgress.student_id.in_(ids or [0]), ModuleProgress.quiz_passed_at.isnot(None))
                      .group_by(ModuleProgress.student_id).all())
        return render_template("admin/registrations.html", page=page, search=search, district_id=district_id,
                               districts=District.query.order_by(District.name_ru).all(), passed=passed,
                               total_modules=len(content().modules))

    @app.route("/admin/attempts")
    @admin_required("attempts")
    def admin_attempts():
        q = (db.session.query(QuizAttempt, Student, School)
             .join(Student, QuizAttempt.student_id == Student.id)
             .join(School, Student.school_id == School.id))
        module_id = request.args.get("module", "")
        if module_id in content().module_by_id:
            q = q.filter(QuizAttempt.module_id == module_id)
        status = request.args.get("status", "")
        if status in ("passed", "failed"):
            q = q.filter(QuizAttempt.passed.is_(status == "passed"))
        page = q.order_by(QuizAttempt.id.desc()).paginate(page=request.args.get("page", 1, type=int),
                                                          per_page=50, error_out=False)
        return render_template("admin/attempts.html", page=page, status=status, module_id=module_id,
                               modules=content().modules, module_by_id=content().module_by_id)

    @app.route("/admin/statistics")
    @admin_required("statistics")
    def admin_statistics():
        stats = collect_stats()
        rows = student_rows()
        districts = group_stats(rows, lambda r: r["district"].name_ru)
        schools = group_stats(rows, lambda r: r["school"].name_ru)
        grades = sorted(group_stats(rows, lambda r: r["student"].grade), key=lambda x: int(x["name"]))
        qstats = question_stats()
        hardest = []
        for qid, s in qstats.items():
            q = content().question_by_id.get(qid)
            if q:
                hardest.append(dict(s, id=qid, text=q["prompt"]["ru"][:110]))
        hardest.sort(key=lambda x: (x["pct_correct"], -x["answers"]))
        charts = {
            "districts": chart("bar", "Средний лучший % по районам", districts, "avg"),
            "grades": chart("bar", "Средний лучший % по классам / курсам", grades, "avg"),
        }
        return render_template("admin/statistics.html", stats=stats, districts=districts, schools=schools[:50],
                               grades=grades, hardest=hardest[:10], charts=charts)

    @app.get("/admin/stats.json")
    @admin_required("statistics")
    def admin_stats_json():
        s = collect_stats()
        return jsonify(
            unique_students=s["unique_students"], students_started=s["students_started"],
            students_tested=s["students_tested"], quiz_attempts=s["quiz_attempts"],
            certificates=s["certificates"],
            modules=[dict({k: v for k, v in m.items() if k != "module"}, id=m["module"]["id"]) for m in s["modules"]],
        )

    # --- schools, colleges, universities and districts
    @app.route("/admin/schools")
    @admin_required("schools")
    def admin_schools():
        schools = (db.session.query(School, District).join(District, School.district_id == District.id)
                   .order_by(District.name_ru, School.name_ru).limit(500).all())
        return render_template("admin/schools.html", schools=schools, regions=Region.query.all(),
                               districts=District.query.order_by(District.name_ru).all())

    @app.post("/admin/districts/add")
    @admin_required("schools")
    def admin_district_add():
        name = clean_text(request.form.get("name_ru"))
        region = db.session.get(Region, request.form.get("region_id", type=int) or 0)
        if not name or not region:
            flash("Укажите регион и название района.", "error")
        elif District.query.filter_by(region_id=region.id, name_ru=name).first():
            flash("Такой район уже есть.", "error")
        else:
            db.session.add(District(region_id=region.id, name_ru=name, name_kk=clean_text(request.form.get("name_kk")) or name))
            audit("district_add", name)
            db.session.commit()
            flash("Район добавлен.", "success")
        return redirect(url_for("admin_schools"))

    @app.post("/admin/schools/add")
    @admin_required("schools")
    def admin_school_add():
        name = clean_text(request.form.get("name_ru"), 250)
        district = db.session.get(District, request.form.get("district_id", type=int) or 0)
        inst_type = clean_text(request.form.get("institution_type")).lower()
        if inst_type not in CATEGORIES:
            inst_type = "school"
        if not name or not district:
            flash("Укажите район и название учебного заведения.", "error")
        elif School.query.filter_by(district_id=district.id, name_ru=name).first():
            flash("Такое учебное заведение уже есть.", "error")
        else:
            db.session.add(School(
                district_id=district.id,
                name_ru=name,
                name_kk=clean_text(request.form.get("name_kk"), 250) or name,
                institution_type=inst_type,
                is_demo=request.form.get("is_demo") == "on",
            ))
            audit("school_add", f"{inst_type}:{name}")
            db.session.commit()
            flash("Учебное заведение добавлено.", "success")
        return redirect(url_for("admin_schools"))

    @app.post("/admin/schools/<int:school_id>/toggle")
    @admin_required("schools")
    def admin_school_toggle(school_id):
        school = db.get_or_404(School, school_id)
        school.is_active = not school.is_active
        audit("school_toggle", f"{school.id}:{school.is_active}")
        db.session.commit()
        return redirect(url_for("admin_schools"))

    @app.post("/admin/schools/import")
    @admin_required("schools")
    def admin_school_import():
        f = request.files.get("file")
        if not f or not f.filename.lower().endswith(".csv"):
            flash("Загрузите файл в формате .csv.", "error")
            return redirect(url_for("admin_schools"))
        try:
            text = f.stream.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            flash("Файл должен быть в кодировке UTF-8.", "error")
            return redirect(url_for("admin_schools"))
        added = skipped = 0
        for i, row in enumerate(csv.DictReader(io.StringIO(text))):
            if i >= 5000:
                break
            rn, dn, sn = clean_text(row.get("region")), clean_text(row.get("district")), clean_text(row.get("school"), 250)
            if not (rn and dn and sn):
                skipped += 1
                continue
            inst_type = clean_text(row.get("type") or row.get("category")).lower()
            if inst_type not in CATEGORIES:
                inst_type = "school"
            region = Region.query.filter_by(name_ru=rn).first()
            if region is None:
                region = Region(name_ru=rn, name_kk=clean_text(row.get("region_kk")) or rn)
                db.session.add(region)
                db.session.flush()
            district = District.query.filter_by(region_id=region.id, name_ru=dn).first()
            if district is None:
                district = District(region_id=region.id, name_ru=dn, name_kk=clean_text(row.get("district_kk")) or dn)
                db.session.add(district)
                db.session.flush()
            if School.query.filter_by(district_id=district.id, name_ru=sn).first():
                skipped += 1
                continue
            db.session.add(School(
                district_id=district.id,
                name_ru=sn,
                name_kk=clean_text(row.get("school_kk"), 250) or sn,
                institution_type=inst_type,
            ))
            db.session.flush()
            added += 1
        audit("school_import", f"added={added} skipped={skipped}")
        db.session.commit()
        flash(f"Импорт завершён: добавлено {added}, пропущено {skipped}.", "success")
        return redirect(url_for("admin_schools"))

    # --- content overview (content itself is edited in game_content.json)
    @app.route("/admin/content")
    @admin_required("content")
    def admin_content():
        qstats = question_stats()
        modules = []
        for m in content().modules:
            scenes = m["scenes"]
            audio_ok = sum(1 for s in scenes for lang in ("ru", "kk") if content().audio_available(s["audio"][lang]))
            modules.append({"module": m, "scenes": len(scenes),
                            "interactive": sum(1 for s in scenes if s.get("interaction")),
                            "audio_ok": audio_ok, "audio_total": 2 * len(scenes),
                            "questions": [dict(q=q, **qstats.get(q["id"], {"answers": 0, "pct_correct": None}))
                                          for q in m["quiz"]["questions"]]})
        return render_template("admin/content.html", modules=modules)


    @app.route("/health")
    def health():
        return {"status": "ok"}, 200


    # --- Excel export
    @app.route("/admin/export/<kind>.xlsx")
    @admin_required("export")
    def admin_export(kind):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        if kind == "registrations":
            ws.title = "Участники"
            ws.append(["ID", "Фамилия", "Имя", "Категория", "Район", "Учебное заведение", "Класс / Курс", "Язык",
                       "Модулей сдано", "Средний лучший %", "Сертификат", "Дата регистрации"])
            for r in student_rows():
                s = r["student"]
                ws.append([safe_cell(x) for x in (
                    s.id, s.last_name, s.first_name, s.category_label_ru, r["district"].name_ru, r["school"].name_ru,
                    s.grade, s.language, r["passed"], round(r["avg_best"]) if r["avg_best"] is not None else "",
                    s.certificate.code if s.certificate else "", s.created_at.strftime("%Y-%m-%d %H:%M"))])
        elif kind == "attempts":
            ws.title = "Попытки тестов"
            ws.append(["ID", "Участник (ID)", "ФИО", "Категория", "Учебное заведение", "Класс / Курс", "Модуль",
                       "Баллы", "Макс.", "%", "Сдан", "Дата"])
            q = (db.session.query(QuizAttempt, Student, School).join(Student, QuizAttempt.student_id == Student.id)
                 .join(School, Student.school_id == School.id).order_by(QuizAttempt.id))
            for a, s, school in q:
                ws.append([safe_cell(x) for x in (
                    a.id, s.id, s.full_name, s.category_label_ru, school.name_ru, s.grade,
                    content().module_by_id[a.module_id]["title"]["ru"],
                    a.score, a.max_score, a.percent, "да" if a.passed else "нет", a.created_at.strftime("%Y-%m-%d %H:%M"))])
        elif kind == "progress":
            ws.title = "Прогресс по модулям"
            ws.append(["Участник (ID)", "ФИО", "Модуль", "Урок завершён", "Тест сдан", "Лучший %", "Попыток"])
            attempts = {f"{sid}:{mid}": n for sid, mid, n in
                        db.session.query(QuizAttempt.student_id, QuizAttempt.module_id, func.count(QuizAttempt.id))
                        .group_by(QuizAttempt.student_id, QuizAttempt.module_id).all()}
            q = db.session.query(ModuleProgress, Student).join(Student, ModuleProgress.student_id == Student.id) \
                .order_by(Student.id, ModuleProgress.module_id)
            for p, s in q:
                ws.append([safe_cell(x) for x in (
                    s.id, s.full_name, content().module_by_id.get(p.module_id, {"title": {"ru": p.module_id}})["title"]["ru"],
                    p.learning_completed_at.strftime("%Y-%m-%d") if p.learning_completed_at else "",
                    p.quiz_passed_at.strftime("%Y-%m-%d") if p.quiz_passed_at else "",
                    p.best_percent if p.best_percent is not None else "", attempts.get(f"{s.id}:{p.module_id}", 0))])
        else:
            abort(404)
        audit("export", kind)
        db.session.commit()
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=f"{kind}_{datetime.now():%Y%m%d}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


_DUMMY = {}


def _dummy_hash():
    if "hash" not in _DUMMY:
        _DUMMY["hash"] = generate_password_hash(secrets.token_hex(16))
    return _DUMMY["hash"]


# `flask --app app run` finds create_app() automatically; production: gunicorn "app:create_app()".
if __name__ == "__main__":
    create_app().run(debug=os.environ.get("FLASK_DEBUG") == "1", host="0.0.0.0",
                     port=int(os.environ.get("PORT", 5000)))


from werkzeug.middleware.proxy_fix import ProxyFix
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)