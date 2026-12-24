import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from harness import db, events, filestore, secrets, settings
from harness.models import CampaignBrief
from harness.tools import plan as plan_tools
from scripts import seed_su_brand

BRIEF = dict(brand_id="su", product="Undergraduate admission", objective="leads",
             audience="HSC graduates and parents", platforms=["facebook"], language="bn",
             message="Spring 2027 admission is open", cta="আজই আবেদন করো")


@pytest.fixture
def client(conn):
    seed_su_brand.seed(conn, download_fonts=False)
    from harness.api.app import create_app
    with TestClient(create_app()) as c:
        yield c


def new_job(client, key="k1", brief=None, force=False):
    r = client.post("/campaigns", json=brief or BRIEF)
    assert r.status_code == 201, r.text
    cid = r.json()["campaign_id"]
    r = client.post(f"/campaigns/{cid}/jobs" + ("?force=true" if force else ""), headers={"Idempotency-Key": key})
    return cid, r


def ready_deliverable(conn, job_id, flags=None, qc_failed=False):
    """A deliverable as the worker leaves it: files written, QC done, waiting for review."""
    brief = CampaignBrief(**BRIEF)
    plan = plan_tools.build_fallback_plan(brief, plan_tools.skeletons(brief))
    plan.deliverables[0].caption = "তোমার নতুন অধ্যায় শুরু হোক এখানে। হটলাইন 16701"
    plan.deliverables[0].hashtags = ["#Admission", "#Dhaka"]
    did = plan_tools.save_plan(conn, job_id, plan)["deliverable_ids"][0]
    for w, h in ((1080, 1350), (1080, 1080)):
        path = filestore.deliverable_dir(job_id, did) / f"facebook_{w}x{h}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (w, h), (43, 49, 117)).save(path)
        conn.execute("INSERT INTO asset(id, deliverable_id, path, mime, width, height, sha256, platform, created_at)"
                     " VALUES (?,?,?,?,?,?,?,?,?)", (db.new_id("as"), did, str(path), "image/png", w, h, "x",
                                                     "facebook", db.now()))
    bg = filestore.task_dir(job_id, "t_bg") / "background.png"
    bg.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1024, 1024), (90, 120, 160)).save(bg)
    checks = [{"name": "text_fits", "severity": "blocking", "passed": not qc_failed, "evidence": "", "size": "1080x1350"}]
    conn.execute("UPDATE deliverable SET status='pending_review', flags=?, qc_report=?, background=? WHERE id=?",
                 (json.dumps(flags or []), json.dumps({"deliverable_id": did, "checks": checks}),
                  json.dumps({"path": str(bg), "provider": "cloudflare_flux_schnell", "model": "@cf/flux",
                              "prompt": "campus"}), did))
    return did


def test_brief_field_errors(client):
    r = client.post("/campaigns", json={**BRIEF, "platforms": ["tiktok"], "objective": "fame", "cta": ""})
    assert r.status_code == 422
    fields = {e["field"] for e in r.json()["errors"]}
    assert {"platforms", "objective"} <= fields
    assert all(e["message"] for e in r.json()["errors"])


def test_unknown_brand_is_a_field_error(client):
    r = client.post("/campaigns", json={**BRIEF, "brand_id": "nope"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "brand_id"


def test_idempotent_double_submit(client, conn):
    cid, first = new_job(client, "same")
    assert first.status_code == 202
    second = client.post(f"/campaigns/{cid}/jobs", headers={"Idempotency-Key": "same"})
    assert second.status_code == 200 and second.json()["job_id"] == first.json()["job_id"]
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 1
    assert client.post(f"/campaigns/{cid}/jobs").status_code == 400  # the key is required


def test_fingerprint_conflict_409(client):
    cid, first = new_job(client, "a")
    r = client.post(f"/campaigns/{cid}/jobs", headers={"Idempotency-Key": "b"})
    assert r.status_code == 409 and r.json()["job_id"] == first.json()["job_id"]
    forced = client.post(f"/campaigns/{cid}/jobs?force=true", headers={"Idempotency-Key": "b"})
    assert forced.status_code == 202 and forced.json()["job_id"] != first.json()["job_id"]


def test_sse_catch_up_from_last_event_id(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    first = events.since(conn, job_id, 0)[-1]["id"]
    events.emit(conn, job_id, "task_started", {"type": "plan.concepts"})
    events.emit(conn, job_id, "task_succeeded", {"type": "plan.concepts"})
    r = client.get(f"/jobs/{job_id}/events?follow=false", headers={"Last-Event-ID": str(first)})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    body = r.text
    assert "event: job_created" not in body
    assert "event: task_started" in body and "event: task_succeeded" in body
    assert f"id: {first + 1}" in body


def test_job_detail_and_list(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    detail = client.get(f"/jobs/{job_id}").json()
    assert detail["status"] in ("running", "queued") and detail["brief"]["brand_id"] == "su"
    assert [t["type"] for t in detail["tasks"]] == ["plan.concepts", "plan.details"]
    assert client.get("/jobs").json()[0]["id"] == job_id


def test_patch_rerenders_without_new_background(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    did = ready_deliverable(conn, job_id)
    r = client.patch(f"/deliverables/{did}", json={"headline": "নতুন শিরোনাম, নতুন স্বপ্ন", "remember": True})
    assert r.status_code == 202, r.text
    types = [t[0] for t in conn.execute("SELECT type FROM task WHERE deliverable_id=? ORDER BY rowid", (did,))]
    assert types == ["image.compose", "qc.image"]
    spec = json.loads(conn.execute("SELECT spec FROM deliverable WHERE id=?", (did,)).fetchone()[0])
    assert spec["headline"] == "নতুন শিরোনাম, নতুন স্বপ্ন"
    assert conn.execute("SELECT status FROM deliverable WHERE id=?", (did,)).fetchone()[0] == "generating"
    note = conn.execute("SELECT text FROM feedback_note WHERE brand_id='su'").fetchone()
    assert note and "নতুন শিরোনাম" in note[0]


def test_regenerate_background_uses_new_seed(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    did = ready_deliverable(conn, job_id)
    assert client.post(f"/deliverables/{did}/regenerate", json={"part": "background"}).status_code == 202
    assert client.post(f"/deliverables/{did}/regenerate", json={"part": "background"}).status_code == 409  # one at a time
    rows = conn.execute("SELECT type, input FROM task WHERE deliverable_id=? ORDER BY rowid", (did,)).fetchall()
    assert [r[0] for r in rows] == ["image.background", "image.compose", "qc.image"]
    assert json.loads(rows[0][1])["seed"]


def test_approve_blocked_needs_reason(client, conn):
    _, r = new_job(client)
    did = ready_deliverable(conn, r.json()["job_id"], qc_failed=True,
                            flags=[{"check": "text_fits", "action": "edit", "evidence": "overflow", "size": "1080x1350"}])
    r = client.post(f"/deliverables/{did}/approve", json={})
    assert r.status_code == 422 and "override_reason" in r.text
    r = client.post(f"/deliverables/{did}/approve", json={"override_reason": "Checked by hand, the text is fine"})
    assert r.status_code == 200
    ev = conn.execute("SELECT override_reason FROM guardrail_event WHERE result='override'").fetchone()
    assert ev[0] == "Checked by hand, the text is fine"


def test_approve_copies_to_library_with_provenance(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    did = ready_deliverable(conn, job_id)
    r = client.post(f"/deliverables/{did}/approve", json={"note": "good"})
    assert r.status_code == 200
    folder = filestore.inside_data(r.json()["library_path"])
    assert (folder / "facebook_1080x1350.png").exists()
    prov = json.loads((folder / "provenance.json").read_text(encoding="utf-8"))
    assert prov["deliverable_id"] == did and prov["brand"]["profile_version"] >= 1
    assert prov["background"]["provider"] == "cloudflare_flux_schnell" and prov["spec"]["headline"]
    assert conn.execute("SELECT status FROM deliverable WHERE id=?", (did,)).fetchone()[0] == "approved"
    lib = client.get("/library").json()
    assert lib[0]["deliverable_id"] == did and lib[0]["files"]


def test_reject_records_review(client, conn):
    _, r = new_job(client)
    did = ready_deliverable(conn, r.json()["job_id"])
    assert client.post(f"/deliverables/{did}/reject", json={"note": "too plain"}).status_code == 200
    assert conn.execute("SELECT action, note FROM review_event WHERE deliverable_id=?", (did,)).fetchone()[:] == \
        ("rejected", "too plain")


def test_download_zip_contents(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    ready_deliverable(conn, job_id)
    r = client.get(f"/jobs/{job_id}/download")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "captions.txt" in names and sum(n.endswith(".png") for n in names) == 2
    captions = z.read("captions.txt").decode("utf-8")
    assert "হটলাইন 16701" in captions and "#Admission" in captions


def test_asset_file_served(client, conn):
    _, r = new_job(client)
    did = ready_deliverable(conn, r.json()["job_id"])
    asset = client.get(f"/deliverables/{did}").json()["assets"][0]
    r = client.get(asset["url"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_manual_plan_form(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    form = client.get(f"/jobs/{job_id}/plan").json()
    assert form["deliverables"][0]["id"] == "post1_bn"
    form["deliverables"][0]["headline"] = "স্বপ্ন গড়ো আমাদের সাথে"
    form["deliverables"][0]["caption"] = "স্প্রিং ২০২৭ সেশনে ভর্তি চলছে। আজই আবেদন করো।"
    form["deliverables"][0]["subline"] = "স্প্রিং ২০২৭ সেশনে ভর্তি চলছে"
    r = client.post(f"/jobs/{job_id}/plan", json=form)
    assert r.status_code == 202, r.text
    assert conn.execute("SELECT COUNT(*) FROM task WHERE job_id=? AND type='image.background'", (job_id,)).fetchone()[0] == 1
    bad = {**form, "deliverables": [{**form["deliverables"][0], "headline": "বিশেষ ডিসকাউন্ট"}]}
    r = client.post(f"/jobs/{job_id}/plan", json=bad)
    assert r.status_code == 422 and "banned_words" in r.text


def test_cancel(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    assert client.post(f"/jobs/{job_id}/cancel").status_code == 202
    assert client.get(f"/jobs/{job_id}").json()["status"] == "cancelled"


def test_tools_toggle_writes_history(client):
    r = client.patch("/system/tools/image.background", json={"adapter": "hf_inference", "enabled": False})
    assert r.status_code == 200
    tools = {t["name"]: t for t in client.get("/system/tools").json()}
    hf = next(a for a in tools["image.background"]["adapters"] if a["name"] == "hf_inference")
    assert hf["enabled"] is False
    hist = client.get("/system/settings/history").json()
    assert hist[0]["key"] == "tool.image.background.adapter.hf_inference.enabled" and hist[0]["value"] is False
    r = client.patch("/system/tools/image.background", json={"adapter": "local_cpu_sd15_lcm", "enabled": True})
    assert r.status_code == 422  # disabled in tools.yaml: the console cannot turn it on


def test_system_screens(client):
    health = client.get("/system/health").json()
    assert {"ollama", "model", "edge", "disk_free_gb", "ram_total_gb", "cloudflare_configured"} <= set(health)
    usage = client.get("/system/usage").json()
    assert usage["providers"]["cloudflare_flux_schnell"]["allocation"] == 10000
    assert client.get("/system/models").json()["planner"]["model"] == "qwen3:4b"
    assert "slot_limits" in client.get("/system/guardrails").json()["rules"]
    prompts = client.get("/system/prompts").json()
    assert any(p["name"] == "planner_details_v1" for p in prompts)


def test_trace(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    trace = client.get(f"/jobs/{job_id}/trace").json()
    assert [t["type"] for t in trace["tasks"]] == ["plan.concepts", "plan.details"]
    assert "provider_calls" in trace and "guardrail_events" in trace


def test_brand_get_and_put(client):
    b = client.get("/brands/su").json()
    assert b["identity"]["brand_name"]
    version = b["profile_version"]
    b["voice"]["tone_words"] = ["warm", "hopeful"]
    r = client.put("/brands/su", json=b)
    assert r.status_code == 200 and r.json()["profile_version"] == version + 1
    assert client.get("/brands").json()[0]["id"] == "su"


def test_responses_redact_secret(client):
    secrets.set("cloudflare_api_token", "SUPERSECRETTOKEN12345")
    r = client.post("/campaigns", json={**BRIEF, "message": "admission SUPERSECRETTOKEN12345 open"})
    assert "SUPERSECRETTOKEN12345" not in r.text
    cid = r.json()["campaign_id"]
    assert "SUPERSECRETTOKEN12345" not in client.get(f"/campaigns/{cid}").text


def test_cors_only_local_studio(client):
    ok = client.options("/jobs", headers={"Origin": "http://127.0.0.1:3000", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"
    bad = client.options("/jobs", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_regenerate_all_writes_new_copy_then_new_picture(client, conn):
    from harness import worker
    from tests.fakes import CONCEPTS, FakeGateway, copy
    from tests.test_end_to_end import FakeRouter, make_services
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    gw = FakeGateway([CONCEPTS, copy(), copy(headline="নতুন দিনের নতুন স্বপ্ন")])
    w = worker.Worker(conn, make_services(gw, FakeRouter())(conn))
    w.run_until_idle()
    did = client.get(f"/jobs/{job_id}").json()["deliverables"][0]["id"]
    assert client.post(f"/deliverables/{did}/regenerate", json={"part": "all"}).status_code == 202
    w.run_until_idle()
    d = client.get(f"/deliverables/{did}").json()
    assert d["status"] == "pending_review" and d["spec"]["headline"] == "নতুন দিনের নতুন স্বপ্ন"
    assert conn.execute("SELECT COUNT(*) FROM task WHERE deliverable_id=? AND type='image.background'",
                        (did,)).fetchone()[0] == 2
    assert client.get(f"/jobs/{job_id}").json()["status"] == "needs_review"


def test_brand_logo_served(client):
    r = client.get("/brands/su/logo/light")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get("/brands/su/logo/sideways").status_code == 404


def test_task_files_only_for_a_task_of_that_job(client, conn):
    (settings.DATA / "secret-ish.json").write_text('{"x": 1}', encoding="utf-8")
    assert client.get("/jobs/../tasks/../files/secret-ish.json").status_code == 404
    assert client.get("/jobs/%2E%2E/tasks/%2E%2E/files/secret-ish.json").status_code == 404
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    task_id = conn.execute("SELECT id FROM task WHERE job_id=?", (job_id,)).fetchone()[0]
    folder = filestore.task_dir(job_id, task_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "prompt.json").write_text('{"messages": []}', encoding="utf-8")
    assert client.get(f"/jobs/{job_id}/tasks/{task_id}/files/prompt.json").json() == {"messages": []}


def test_health_and_usage_show_the_hosted_planner_and_speech(client, conn):
    now = db.now()
    for i, (provider, units, t_in, t_out) in enumerate([("cloudflare_llm", 4.0, 140, 100), ("cloudflare_speech", 7.8, 0, 0),
                                                        ("ollama", 0, 800, 150)]):
        conn.execute("INSERT INTO provider_call(id, provider, outcome, units_used, tokens_in, tokens_out, at)"
                     " VALUES (?,?,?,?,?,?,?)", (f"p{i}", provider, "ok", units, t_in, t_out, now))
    health = client.get("/system/health").json()
    assert health["planner_hosted"]["name"] == "@cf/google/gemma-4-26b-a4b-it"
    assert health["planner_hosted"]["ok"] is False  # no Cloudflare key in the test keyring
    usage = client.get("/system/usage").json()
    assert usage["planner"]["hosted"] == {"calls_today": 1, "tokens_in": 140, "tokens_out": 100, "units_today": 4.0}
    assert usage["planner"]["local"]["calls_today"] == 1
    assert usage["speech"] == {"calls_today": 1, "units_today": 7.8}
    assert usage["providers"]["cloudflare_flux_schnell"]["units_today"] == 11.8  # one shared allocation


def test_unbranded_profile_exists_once_the_api_starts(client):
    ids = [b["id"] for b in client.get("/brands").json()]
    assert "general" in ids and "su" in ids


def _two_colour_logo() -> bytes:
    im = Image.new("RGBA", (400, 200), (255, 255, 255, 255))
    im.paste((192, 57, 43, 255), (0, 0, 260, 200))
    im.paste((31, 78, 153, 255), (270, 40, 400, 160))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_a_logo_gives_its_colours_to_a_brand_that_still_has_the_starting_colours(client, conn):
    from harness.brand import profile
    b = profile.create_simple(conn, "Rahim Bakery")
    r = client.post(f"/brands/{b.id}/logo", content=_two_colour_logo(), headers={"Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    colours = profile.get(conn, b.id).visual.colors
    assert r.json()["colors_from_logo"]["primary"] == colours.primary
    assert colours.primary not in ("#1F3A5F",) and colours.secondary != "#3D5A80"
    assert profile.get(conn, b.id).visual.gradient == [colours.primary, colours.secondary]


def test_a_logo_does_not_replace_colours_the_user_chose(client, conn):
    from harness.brand import profile
    b = profile.create_simple(conn, "Blue Shop")
    profile.update_simple(conn, b.id, {"primary": "#123456"})
    r = client.post(f"/brands/{b.id}/logo", content=_two_colour_logo(), headers={"Content-Type": "image/png"})
    assert r.json()["colors_from_logo"] is None and profile.get(conn, b.id).visual.colors.primary == "#123456"
    su_before = profile.get(conn, "su").visual.colors
    client.post("/brands/su/logo", content=_two_colour_logo(), headers={"Content-Type": "image/png"})
    assert profile.get(conn, "su").visual.colors == su_before


def test_logo_upload_sets_the_brand_logo(client, conn):
    from harness.brand import profile
    b = profile.create_simple(conn, "Green Leaf Cafe")
    buf = io.BytesIO()
    Image.new("RGBA", (400, 120), (10, 125, 59, 255)).save(buf, "PNG")
    r = client.post(f"/brands/{b.id}/logo", content=buf.getvalue(), headers={"Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    after = profile.get(conn, b.id)
    assert after.visual.logo_light == f"brands/{b.id}/logo/logo.png" and after.profile_version == b.profile_version + 1
    with Image.open(settings.DATA / after.visual.logo_light) as im:
        assert im.size == (400, 120)
    assert client.post(f"/brands/{b.id}/logo", content=b"not an image",
                       headers={"Content-Type": "image/png"}).status_code == 422
    assert client.post("/brands/nope/logo", content=buf.getvalue()).status_code == 404


# --- designs, Story and alternatives ----------------------------------------------------------------------------

def _spec(conn, did):
    return json.loads(conn.execute("SELECT spec FROM deliverable WHERE id=?", (did,)).fetchone()[0])


def _types(conn, did):
    return [t[0] for t in conn.execute("SELECT type FROM task WHERE deliverable_id=? ORDER BY rowid", (did,))]


def test_changing_the_design_rerenders_and_keeps_the_picture(client, conn):
    _, r = new_job(client)
    did = ready_deliverable(conn, r.json()["job_id"])
    r = client.patch(f"/deliverables/{did}", json={"template_id": "post_split"})
    assert r.status_code == 202, r.text
    assert _spec(conn, did)["template_id"] == "post_split" and _types(conn, did) == ["image.compose", "qc.image"]


def test_an_unknown_design_is_a_field_error(client, conn):
    _, r = new_job(client)
    did = ready_deliverable(conn, r.json()["job_id"])
    r = client.patch(f"/deliverables/{did}", json={"template_id": "post_nope"})
    assert r.status_code == 422 and "template_id" in r.text


def test_asking_for_a_story_rerenders_the_post(client, conn):
    _, r = new_job(client)
    did = ready_deliverable(conn, r.json()["job_id"])
    assert client.patch(f"/deliverables/{did}", json={"story": True, "remember": True}).status_code == 202
    assert _spec(conn, did)["story"] is True and _types(conn, did) == ["image.compose", "qc.image"]


def test_alternatives_are_two_new_posts_with_the_other_designs_and_new_pictures(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    did = ready_deliverable(conn, job_id)
    r = client.post(f"/deliverables/{did}/variants", json={})
    assert r.status_code == 202, r.text
    new = r.json()["deliverable_ids"]
    assert new == [f"{did}-v1", f"{did}-v2"]
    root = _spec(conn, did)
    specs = [_spec(conn, n) for n in new]
    assert {s["template_id"] for s in specs} == {"post_bold", "post_split"}
    assert all(s["variant_of"] == did and s["headline"] == root["headline"] for s in specs)
    for n in new:
        rows = conn.execute("SELECT type, input FROM task WHERE deliverable_id=? ORDER BY rowid", (n,)).fetchall()
        assert [x[0] for x in rows] == ["image.background", "image.compose", "qc.image"]
        assert json.loads(rows[0][1])["seed"]  # a new picture, not the same one again
    assert conn.execute("SELECT status FROM job WHERE id=?", (job_id,)).fetchone()[0] == "running"


def test_alternatives_of_an_alternative_belong_to_the_first_post(client, conn):
    _, r = new_job(client)
    did = ready_deliverable(conn, r.json()["job_id"])
    first = client.post(f"/deliverables/{did}/variants", json={}).json()["deliverable_ids"]
    more = client.post(f"/deliverables/{first[0]}/variants", json={}).json()["deliverable_ids"]
    assert more == [f"{did}-v3", f"{did}-v4"] and all(_spec(conn, n)["variant_of"] == did for n in more)


def test_alternatives_stop_after_six(client, conn):
    _, r = new_job(client)
    did = ready_deliverable(conn, r.json()["job_id"])
    for _ in range(3):
        assert client.post(f"/deliverables/{did}/variants", json={}).status_code == 202
    r = client.post(f"/deliverables/{did}/variants", json={})
    assert r.status_code == 409


def test_saving_one_option_sets_the_waiting_others_aside(client, conn):
    _, r = new_job(client)
    did = ready_deliverable(conn, r.json()["job_id"])
    v1, v2 = client.post(f"/deliverables/{did}/variants", json={}).json()["deliverable_ids"]
    conn.execute("UPDATE deliverable SET status='pending_review' WHERE id=?", (v1,))
    r = client.post(f"/deliverables/{v1}/approve", json={})
    assert r.status_code == 200, r.text
    assert r.json()["set_aside"] == [did]  # v2 is still being made: left alone
    status = {d: conn.execute("SELECT status FROM deliverable WHERE id=?", (d,)).fetchone()[0] for d in (did, v1, v2)}
    assert status == {did: "rejected", v1: "approved", v2: "generating"}


def test_a_full_redo_of_an_alternative_rewrites_that_alternative(client, conn):
    _, r = new_job(client)
    did = ready_deliverable(conn, r.json()["job_id"])
    v1, _ = client.post(f"/deliverables/{did}/variants", json={}).json()["deliverable_ids"]
    conn.execute("UPDATE task SET status='done' WHERE deliverable_id=?", (v1,))
    conn.execute("UPDATE deliverable SET status='pending_review' WHERE id=?", (v1,))
    r = client.post(f"/deliverables/{v1}/regenerate", json={"part": "all"})
    assert r.status_code == 202, r.text
    task = conn.execute("SELECT input FROM task WHERE deliverable_id=? AND type='plan.details'", (v1,)).fetchone()
    sk = json.loads(task[0])["skeletons"][0]
    assert sk["id"] == _spec(conn, v1)["id"] and sk["template_id"] == _spec(conn, v1)["template_id"]


def test_the_job_shows_each_posts_design_story_slide_and_alternatives(client, conn):
    _, r = new_job(client)
    job_id = r.json()["job_id"]
    did = ready_deliverable(conn, job_id)
    conn.execute("UPDATE deliverable SET spec=json_set(spec, '$.story', json('true'), '$.slide', 2, '$.slides', 3) "
                 "WHERE id=?", (did,))
    v1, _ = client.post(f"/deliverables/{did}/variants", json={}).json()["deliverable_ids"]
    shown = {d["id"]: d for d in client.get(f"/jobs/{job_id}").json()["deliverables"]}
    first, alt = shown[did], shown[v1]
    assert (first["design"], first["design_name"], first["story"], first["slide"], first["slides"]) == \
        ("post_classic", "ক্লাসিক", True, 2, 3)
    assert first["variant_of"] == "" and alt["variant_of"] == did and alt["design_name"] == "বোল্ড"
