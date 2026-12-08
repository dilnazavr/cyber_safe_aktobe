import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_admin_account, create_app  # noqa: E402
from config import TestingConfig  # noqa: E402
from models import School, db  # noqa: E402

FETCH = {"X-Requested-With": "fetch"}
ADMIN_PASSWORD = "Test-Password-123"  # test only


@pytest.fixture()
def app():
    application = create_app(TestingConfig)
    with application.app_context():
        for name, role in (("boss", "superadmin"), ("viewer", "analyst"), ("writer", "editor")):
            create_admin_account(name, ADMIN_PASSWORD, role)
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def any_school(app):
    with app.app_context():
        s = School.query.filter_by(is_active=True).order_by(School.id).first()
        return {"region_id": str(s.district.region_id), "district_id": str(s.district_id), "school_id": str(s.id)}


def register(client, first="Айдана", last="Серикова", grade="8", **override):
    data = {"first_name": first, "last_name": last, "grade": grade, "consent": "on"}
    data.update(any_school(client.application))
    data.update(override)
    return client.post("/register", data=data)


def login_admin(client, username):
    return client.post("/admin/login", data={"username": username, "password": ADMIN_PASSWORD})


def correct_scene_answer(scene):
    inter = scene["interaction"]
    if inter["kind"] == "choice":
        return next(o["id"] for o in inter["options"] if o.get("correct"))
    if inter["kind"] == "find":
        return [i["id"] for i in inter["items"] if i.get("correct")]
    return "opened"


def complete_learning(client, app, module_id):
    module = app.content.module_by_id[module_id]
    for scene in module["scenes"]:
        r = client.post(f"/api/module/{module_id}/scene/{scene['id']}/view", json={}, headers=FETCH)
        assert r.status_code == 200, r.get_json()
        if scene.get("interaction"):
            r = client.post(f"/api/module/{module_id}/scene/{scene['id']}/interact",
                            json={"answer": correct_scene_answer(scene)}, headers=FETCH)
            assert r.status_code == 200, r.get_json()
    r = client.post(f"/api/module/{module_id}/complete", json={}, headers=FETCH)
    assert r.status_code == 200, r.get_json()


def correct_quiz_answers(app, module_id):
    out = {}
    for q in app.content.module_by_id[module_id]["quiz"]["questions"]:
        ids = [o["id"] for o in q["options"] if o.get("correct")]
        out[q["id"]] = ids[0] if q["type"] in ("single", "situation") else ids
    return out


def wrong_quiz_answers(app, module_id):
    out = {}
    for q in app.content.module_by_id[module_id]["quiz"]["questions"]:
        ids = [o["id"] for o in q["options"] if not o.get("correct")]
        out[q["id"]] = ids[0] if q["type"] in ("single", "situation") else ids
    return out


def submit(client, module_id, answers):
    return client.post(f"/api/module/{module_id}/quiz/submit", json={"answers": answers}, headers=FETCH)


def pass_module(client, app, module_id):
    complete_learning(client, app, module_id)
    r = submit(client, module_id, correct_quiz_answers(app, module_id))
    assert r.status_code == 200 and r.get_json()["passed"]
    return r.get_json()


def pass_all(client, app):
    for mid in ["m1", "m2", "m3", "m4"]:
        pass_module(client, app, mid)
