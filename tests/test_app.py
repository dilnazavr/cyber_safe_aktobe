import copy
import io

import pytest

from app import CERT_RE, SCENE_TYPES, ContentError, grade_question, validate_content
from conftest import (FETCH, any_school, complete_learning, correct_quiz_answers, login_admin, pass_all,
                      pass_module, register, submit, wrong_quiz_answers)
from models import AuditLog, District, QuizAttempt, School, Student


# ------------------------------------------------------------------ content ---------------

def test_content_is_valid_and_complete(app):
    raw = app.content.raw
    assert validate_content(raw)
    assert [m["id"] for m in raw["modules"]] == ["m1", "m2", "m3", "m4"]
    used_types = {s["type"] for m in raw["modules"] for s in m["scenes"]}
    assert used_types == SCENE_TYPES, f"unused scene types: {SCENE_TYPES - used_types}"
    for m in raw["modules"]:
        assert any(s.get("interaction") for s in m["scenes"]), m["id"]
        q_types = {q["type"] for q in m["quiz"]["questions"]}
        assert {"single", "multiple", "chat_analysis", "find_suspicious", "situation"} <= q_types, m["id"]
        for s in m["scenes"]:
            assert s["audio"]["ru"].endswith(f"{s['id']}_ru.mp3")
            assert s["audio"]["kk"].endswith(f"{s['id']}_kk.mp3")


def test_validator_rejects_broken_content(app):
    broken = copy.deepcopy(app.content.raw)
    broken["modules"][0]["scenes"][0]["subtitles"]["ru"] = ["не тот текст"]
    broken["modules"][1]["scenes"][2]["type"] = "hologram"
    with pytest.raises(ContentError) as err:
        validate_content(broken)
    assert "m1_s01" in str(err.value) and "m2_s03" in str(err.value)


def test_all_mascot_states_used(app):
    states = {s["mascot"]["state"] for m in app.content.modules for s in m["scenes"]}
    assert {"greeting", "talking", "thinking", "warning", "success"} <= states


# ------------------------------------------------------------------ pages and registration --

def test_home_page_does_not_load_audio(client):
    r = client.get("/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert ".mp3" not in html and "lesson.js" not in html and "<audio" not in html
    assert "CYBER SAFE" in html and "DEMO" in html  # school directory is rendered


def test_security_headers(client):
    r = client.get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert r.headers["X-Frame-Options"] == "DENY"
    register(client)
    assert client.get("/dashboard").headers["Cache-Control"] == "no-store"


def test_reference_data_seeded(app):
    with app.app_context():
        assert District.query.count() == 13
        assert School.query.filter_by(is_demo=True).count() == 26


def test_register_resume_logout(client):
    r = register(client)
    assert r.status_code == 302 and r.headers["Location"].endswith("/dashboard")
    page = client.get("/dashboard").get_data(as_text=True)
    assert "Айдана" in page and "DEMO" in page
    with client.application.app_context():
        student = Student.query.one()
        code = student.resume_code
        assert student.consent_version == "2026-01"
    assert code in page
    client.get("/logout")
    assert client.get("/dashboard").status_code == 302
    r = client.post("/resume", data={"code": code.lower()})
    assert r.headers["Location"].endswith("/dashboard")
    assert "Айдана" in client.get("/dashboard").get_data(as_text=True)


@pytest.mark.parametrize("override, message", [
    ({"consent": ""}, "Необходимо согласие"),
    ({"first_name": "A1"}, "Проверьте имя"),
    ({"grade": "4"}, "Класс должен быть от 5 до 11"),
    ({"school_id": "999999"}, "Выберите регион, район и школу"),
])
def test_registration_is_validated(client, app, override, message):
    r = register(client, **override)
    assert r.status_code == 400
    assert message in r.get_data(as_text=True)
    with app.app_context():
        assert Student.query.count() == 0


def test_registration_rejects_school_from_other_district(client, app):
    with app.app_context():
        d1, d2 = District.query.order_by(District.id).limit(2).all()
        school = School.query.filter_by(district_id=d2.id).first()
        data = {"region_id": str(d1.region_id), "district_id": str(d1.id), "school_id": str(school.id)}
    assert register(client, **data).status_code == 400


def test_hidden_school_not_accepted(client, app):
    ids = any_school(app)
    with app.app_context():
        from models import db
        db.session.get(School, int(ids["school_id"])).is_active = False
        db.session.commit()
    # Explicitly send the ids of the school that was just hidden.
    assert register(client, **ids).status_code == 400


def test_language_switch(client):
    register(client)
    client.get("/lang/kk?next=/dashboard")
    assert "Менің модульдерім" in client.get("/dashboard").get_data(as_text=True)


# ------------------------------------------------------------------ lesson engine --------

def test_lesson_api_does_not_reveal_answers(client):
    register(client)
    data = client.get("/api/module/m1/lesson").get_json()
    assert len(data["scenes"]) == 21
    for scene in data["scenes"]:
        inter = scene.get("interaction")
        if not inter:
            continue
        assert "explanation" not in inter and "result" not in scene
        for entry in inter.get("options", []) + inter.get("items", []):
            assert "correct" not in entry
    after = [s for s in data["scenes"] if s["audio_trigger"] == "after_action"]
    assert after and all("text" not in s and "audio" not in s for s in after)


def test_choice_interaction_is_judged_by_server(client):
    register(client)
    r = client.post("/api/module/m1/scene/m1_s04/interact", json={"answer": "b"}, headers=FETCH)
    res = r.get_json()
    assert res["correct"] is False and res["correct_ids"] == ["a"]
    assert res["explanation"]["ru"].startswith("Обещание")
    assert res["explanation_audio"]["ru"] is None or res["explanation_audio"]["ru"].endswith("m1_s04_explain_ru.mp3")


def test_find_interaction_reveals_narration_after_action(client):
    register(client)
    r = client.post("/api/module/m1/scene/m1_s10/interact", json={"answer": ["f1", "f3", "f5"]}, headers=FETCH)
    res = r.get_json()
    assert res["correct"] is True
    assert "пирамиды" in res["text"]["ru"]
    lesson = client.get("/api/module/m1/lesson").get_json()
    s10 = next(s for s in lesson["scenes"] if s["id"] == "m1_s10")
    assert s10["done"] and "text" in s10 and s10["result"]["correct"] is True


def test_invalid_answers_rejected(client):
    register(client)
    assert client.post("/api/module/m1/scene/m1_s04/interact", json={"answer": "zzz"}, headers=FETCH).status_code == 400
    assert client.post("/api/module/m1/scene/m1_s01/interact", json={"answer": "a"}, headers=FETCH).status_code == 400


def test_post_without_fetch_header_rejected(client):
    register(client)
    assert client.post("/api/module/m1/scene/m1_s01/view", json={}).status_code == 400


def test_resume_point_is_restored(client):
    register(client)
    for sid in ["m1_s01", "m1_s02", "m1_s03"]:
        client.post(f"/api/module/m1/scene/{sid}/view", json={}, headers=FETCH)
    data = client.get("/api/module/m1/lesson").get_json()
    assert data["current_index"] == 2
    assert [s["viewed"] for s in data["scenes"][:4]] == [True, True, True, False]


# ------------------------------------------------------------------ quiz -------------------

def test_quiz_locked_until_learning_completed(client, app):
    register(client)
    assert client.get("/api/module/m1/quiz").status_code == 403
    assert submit(client, "m1", correct_quiz_answers(app, "m1")).status_code == 403
    assert client.get("/module/m1/quiz").status_code == 302
    assert client.post("/api/module/m1/complete", json={}, headers=FETCH).status_code == 409
    complete_learning(client, app, "m1")
    r = client.get("/api/module/m1/quiz")
    assert r.status_code == 200
    for q in r.get_json()["questions"]:
        assert "explanation" not in q and all("correct" not in o for o in q["options"])
    assert client.get("/module/m1/quiz").status_code == 200


def test_quiz_graded_on_server(client, app):
    register(client)
    complete_learning(client, app, "m1")
    good = submit(client, "m1", correct_quiz_answers(app, "m1")).get_json()
    assert good["percent"] == 100 and good["passed"]
    bad = submit(client, "m1", wrong_quiz_answers(app, "m1")).get_json()
    assert bad["percent"] == 0 and not bad["passed"]
    fake = client.post("/api/module/m1/quiz/submit", json={"answers": {}, "score": 999, "percent": 100},
                       headers=FETCH).get_json()
    assert fake["percent"] == 0


def test_result_page_shows_correct_answers_and_explanations(client, app):
    register(client)
    complete_learning(client, app, "m1")
    res = submit(client, "m1", wrong_quiz_answers(app, "m1")).get_json()
    page = client.get(res["result_url"]).get_data(as_text=True)
    assert "Тест не сдан" in page
    assert "Нет, это приманка" in page
    assert "Первую выплату дают для доверия" in page
    assert "Пересмотри сцену с уведомлением" in page
    assert "Пройди урок ещё раз" in page
    other = client.application.test_client()
    register(other, first="Чужой")
    assert other.get(res["result_url"]).status_code == 404


def test_grade_question_partial_credit():
    q = {"type": "multiple", "points": 2, "options": [
        {"id": "a", "correct": True}, {"id": "b", "correct": True}, {"id": "c"}, {"id": "d", "correct": True}]}
    assert grade_question(q, ["a", "b", "d"]) == (True, 2.0)
    assert grade_question(q, ["a", "b"]) == (False, round(2 * 2 / 3, 2))
    assert grade_question(q, ["a", "c"]) == (False, 0.0)
    assert grade_question(q, None) == (False, 0.0)
    single = {"type": "single", "points": 1, "options": [{"id": "x", "correct": True}, {"id": "y"}]}
    assert grade_question(single, "x") == (True, 1.0)
    assert grade_question(single, "y") == (False, 0.0)


def test_quiz_draft_saved_and_restored(client, app):
    register(client)
    complete_learning(client, app, "m1")
    client.post("/api/module/m1/quiz/draft", json={"answers": {"m1_q1": "c", "m1_q2": ["a", "zzz"]}}, headers=FETCH)
    draft = client.get("/api/module/m1/quiz").get_json()["draft"]
    assert draft == {"m1_q1": "c", "m1_q2": ["a"]}


# ------------------------------------------------------------------ progression, certificate

def test_modules_unlock_in_order(client, app):
    register(client)
    assert client.get("/api/module/m2/lesson").status_code == 403
    assert client.get("/module/m2/learn").status_code == 302
    pass_module(client, app, "m1")
    assert client.get("/api/module/m2/lesson").status_code == 200


def test_certificate_pdf_and_verification(client, app):
    register(client)
    for mid in ["m1", "m2", "m3"]:
        pass_module(client, app, mid)
    assert "CSA-" not in client.get("/certificate").get_data(as_text=True)
    assert client.get("/certificate/download").status_code == 302
    pass_module(client, app, "m4")
    page = client.get("/certificate").get_data(as_text=True)
    assert "Серикова" in page
    with app.app_context():
        code = Student.query.one().certificate.code
    assert CERT_RE.match(code)
    pdf = client.get("/certificate/download")
    assert pdf.status_code == 200 and pdf.mimetype == "application/pdf" and pdf.data[:4] == b"%PDF"
    ok = client.get(f"/verify/{code}").get_data(as_text=True)
    assert "Сертификат подлинный" in ok and "Айдана С." in ok and "Серикова" not in ok
    assert "не найден" in client.get("/verify?number=CSA-2026-00000000").get_data(as_text=True)


# ------------------------------------------------------------------ admin: roles, stats, export

def test_admin_login_and_audit(client, app):
    assert client.get("/admin").status_code == 302
    r = client.post("/admin/login", data={"username": "boss", "password": "wrong-password"})
    assert "Неверный логин" in r.get_data(as_text=True)
    assert login_admin(client, "boss").status_code == 302
    page = client.get("/admin").get_data(as_text=True)
    assert "Журнал действий" in page and "login" in page
    with app.app_context():
        actions = {a.action for a in AuditLog.query.all()}
    assert {"login", "login_failed"} <= actions


def test_admin_roles(app):
    analyst, editor = app.test_client(), app.test_client()
    login_admin(analyst, "viewer")
    login_admin(editor, "writer")
    assert analyst.get("/admin/registrations").status_code == 200
    assert analyst.get("/admin/statistics").status_code == 200
    assert analyst.get("/admin/schools").status_code == 403
    assert analyst.get("/admin/content").status_code == 403
    assert editor.get("/admin/schools").status_code == 200
    assert editor.get("/admin/content").status_code == 200
    assert editor.get("/admin/export/registrations.xlsx").status_code == 403
    assert editor.get("/admin/stats.json").status_code == 403
    # Audit log is visible to superadmin only.
    assert "Журнал действий" not in analyst.get("/admin").get_data(as_text=True)


def test_stats_count_students_and_attempts_separately(app):
    c1, c2 = app.test_client(), app.test_client()
    register(c1, first="Первый")
    register(c2, first="Второй")
    complete_learning(c1, app, "m1")
    complete_learning(c2, app, "m1")
    for _ in range(3):
        submit(c1, "m1", wrong_quiz_answers(app, "m1"))
    submit(c2, "m1", correct_quiz_answers(app, "m1"))

    admin = app.test_client()
    login_admin(admin, "viewer")
    stats = admin.get("/admin/stats.json").get_json()
    assert stats["unique_students"] == 2
    assert stats["students_tested"] == 2
    assert stats["quiz_attempts"] == 4
    m1 = next(m for m in stats["modules"] if m["id"] == "m1")
    assert m1["attempts"] == 4 and m1["students_tested"] == 2 and m1["students_passed"] == 1
    with app.app_context():
        assert QuizAttempt.query.count() == 4 and Student.query.count() == 2
    for url in ("/admin", "/admin/statistics", "/admin/attempts?module=m1&status=failed", "/admin/registrations?q=Перв"):
        assert admin.get(url).status_code == 200, url


@pytest.mark.parametrize("kind", ["registrations", "attempts", "progress"])
def test_excel_export(app, kind):
    student = app.test_client()
    register(student, last="-Формула")  # leading "-" must not turn into an Excel formula
    pass_module(student, app, "m1")
    admin = app.test_client()
    login_admin(admin, "viewer")
    r = admin.get(f"/admin/export/{kind}.xlsx")
    assert r.status_code == 200 and r.data[:2] == b"PK"
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(r.data)).active
    assert ws.max_row >= 2
    if kind == "registrations":
        assert ws.cell(row=2, column=2).value == "'-Формула"


def test_school_csv_import_and_toggle(app):
    admin = app.test_client()
    login_admin(admin, "writer")
    csv_data = ("region,district,school,school_kk\n"
                "Актюбинская область,г. Актобе,Школа-гимназия № 21,№ 21 мектеп-гимназия\n"
                "Актюбинская область,Новый район,Школа № 5,\n"
                ",,\n").encode("utf-8")
    r = admin.post("/admin/schools/import", data={"file": (io.BytesIO(csv_data), "schools.csv")},
                   content_type="multipart/form-data", follow_redirects=True)
    assert "добавлено 2, пропущено 1" in r.get_data(as_text=True)
    with app.app_context():
        school = School.query.filter_by(name_ru="Школа-гимназия № 21").one()
        assert school.name_kk == "№ 21 мектеп-гимназия" and not school.is_demo
        assert District.query.filter_by(name_ru="Новый район").count() == 1
        sid = school.id
    admin.post(f"/admin/schools/{sid}/toggle")
    with app.app_context():
        from models import db
        assert db.session.get(School, sid).is_active is False
    assert "Школа-гимназия № 21" not in app.test_client().get("/").get_data(as_text=True)
