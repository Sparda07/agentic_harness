"""The command box: voice to text, and commands that make and change posts."""
import io
import json
import wave

import httpx
import pytest
from fastapi.testclient import TestClient

from harness import db, secrets
from harness.providers.cloudflare import CloudflareSpeech
from scripts import seed_su_brand


@pytest.fixture
def client(conn):
    seed_su_brand.seed(conn, download_fonts=False)
    from harness.api.app import create_app
    with TestClient(create_app()) as c:
        yield c


def wav(seconds: float, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))
    return buf.getvalue()


def speech_answering(monkeypatch, handler):
    secrets.set("cloudflare_api_token", "test-token-1234567890")
    secrets.set("cloudflare_account_id", "a" * 32)
    from harness.api import routes_command
    monkeypatch.setattr(routes_command, "make_speech",
                        lambda: CloudflareSpeech(client=httpx.Client(transport=httpx.MockTransport(handler))))


def test_voice_turns_bangla_speech_into_text(client, conn, monkeypatch):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"success": True, "result": {"text": " একটা পোস্ট বানাও "}})

    speech_answering(monkeypatch, handler)
    r = client.post("/voice", content=wav(3), headers={"Content-Type": "audio/wav"})
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "একটা পোস্ট বানাও", "seconds": 3.0}
    assert seen["language"] == "bn" and seen["task"] == "transcribe" and seen["audio"]
    row = conn.execute("SELECT provider, outcome, units_used FROM provider_call").fetchone()
    assert row["provider"] == "cloudflare_speech" and row["outcome"] == "ok"
    assert row["units_used"] == pytest.approx(46.63 * 3 / 60)


def test_voice_refuses_what_is_not_short_wav_audio(client, monkeypatch):
    speech_answering(monkeypatch, lambda r: httpx.Response(200, json={"result": {"text": "x"}}))
    assert client.post("/voice", content=b"not audio", headers={"Content-Type": "audio/wav"}).status_code == 422
    assert client.post("/voice", content=wav(61, rate=8000), headers={"Content-Type": "audio/wav"}).status_code == 413


def test_voice_without_cloudflare_says_how_to_fix(client):
    r = client.post("/voice", content=wav(2), headers={"Content-Type": "audio/wav"})
    assert r.status_code == 503 and "Cloudflare" in r.json()["message"]


# --- commands ---------------------------------------------------------------------------------------------------

from PIL import Image  # noqa: E402

from harness import command, filestore  # noqa: E402
from harness.brand import profile  # noqa: E402
from harness.core.context import ContextManager  # noqa: E402
from harness.models import CampaignBrief  # noqa: E402
from harness.tools import plan as plan_tools  # noqa: E402
from tests.fakes import FakeGateway  # noqa: E402


class NoModel(FakeGateway):
    def chat(self, *a, **kw):
        raise AssertionError("this command must not need the model")


@pytest.fixture
def seeded(conn):
    seed_su_brand.seed(conn, download_fonts=False)
    profile.ensure_general(conn)
    return conn


def run(conn, text, gateway, **focus):
    return command.handle(conn, text, command.Focus(**focus), gateway, ContextManager(tokenizer_path=None))


def make_job_with_posts(conn, n=1, brand_id="su"):
    """A job as the worker leaves it: n posts, files written, waiting for review."""
    brief = CampaignBrief(brand_id=brand_id, product="Admission", objective="leads", audience="HSC graduates",
                          platforms=["facebook"], language="bn", message="স্প্রিং ২০২৭ সেশনে ভর্তি চলছে",
                          cta="আজই আবেদন করো", post_count=n)
    from harness import orchestrator
    job_id, _ = orchestrator.create_job(conn, brief, f"k-{n}-{brand_id}")
    conn.execute("UPDATE task SET status='succeeded' WHERE job_id=?", (job_id,))
    plan = plan_tools.build_fallback_plan(brief, plan_tools.skeletons(brief))
    dids = plan_tools.save_plan(conn, job_id, plan)["deliverable_ids"]
    for did in dids:
        path = filestore.deliverable_dir(job_id, did) / "facebook_1080x1350.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1080, 1350), (43, 49, 117)).save(path)
        conn.execute("INSERT INTO asset(id, deliverable_id, path, mime, width, height, sha256, platform, created_at)"
                     " VALUES (?,?,?,?,?,?,?,?,?)", (db.new_id("as"), did, str(path), "image/png", 1080, 1350, "x",
                                                     "facebook", db.now()))
        bg = filestore.task_dir(job_id, "tbg") / f"{did}.png"
        bg.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1024, 1024), (90, 120, 160)).save(bg)
        conn.execute("UPDATE deliverable SET status='pending_review', qc_report=?, background=? WHERE id=?",
                     (json.dumps({"deliverable_id": did, "checks": []}), json.dumps({"path": str(bg)}), did))
    return job_id, dids


def test_make_posts_for_a_known_brand(seeded):
    gw = FakeGateway([{"action": "make_posts", "brand": "সোনারগাঁও", "topic": "স্প্রিং ২০২৭ ভর্তি",
                       "message": "স্প্রিং ২০২৭ সেশনে ভর্তি চলছে", "cta": "আজই আবেদন করো", "count": 2}])
    out = run(seeded, "সোনারগাঁওয়ের স্প্রিং ২০২৭ ভর্তির ২টা পোস্ট বানাও", gw)
    assert out["action"] == "make_posts" and out["brand_id"] == "su" and out["job_id"]
    brief = CampaignBrief.model_validate_json(seeded.execute(
        "SELECT c.brief FROM campaign c JOIN job j ON j.campaign_id=c.id WHERE j.id=?", (out["job_id"],)).fetchone()[0])
    assert brief.post_count == 2 and brief.platforms == ["facebook", "instagram"] and brief.language == "bn"
    assert seeded.execute("SELECT COUNT(*) FROM task WHERE job_id=?", (out["job_id"],)).fetchone()[0] >= 1
    assert gw.calls[0]["allow_hosted"] is True  # SU allows hosted text


def test_a_new_brand_is_made_from_its_name_with_the_stated_facts(seeded):
    gw = FakeGateway([{"action": "make_posts", "brand": "রহিম বেকারি", "topic": "নতুন কেক",
                       "message": "নতুন চকলেট কেক এসেছে", "facts": ["01712-345678"]}])
    out = run(seeded, "রহিম বেকারির নতুন চকলেট কেকের পোস্ট বানাও, ফোন 01712-345678", gw)
    b = profile.get(seeded, out["brand_id"])
    assert b.identity.brand_name == "রহিম বেকারি" and "01712-345678" in b.identity.facts
    assert b.visual.footer == "01712-345678"
    assert "রহিম বেকারি" in out["reply"]
    brief = CampaignBrief.model_validate_json(seeded.execute(
        "SELECT c.brief FROM campaign c JOIN job j ON j.campaign_id=c.id WHERE j.id=?", (out["job_id"],)).fetchone()[0])
    assert "01712-345678" in brief.message and brief.cta


def test_no_brand_named_and_nothing_in_focus_makes_an_unbranded_post(seeded):
    out = run(seeded, "ঈদের শুভেচ্ছা পোস্ট বানাও",
              FakeGateway([{"action": "make_posts", "topic": "ঈদ", "message": "ঈদ মোবারক"}]))
    assert out["brand_id"] == "general" and out["job_id"]


def test_no_brand_named_keeps_the_brand_in_focus(seeded):
    out = run(seeded, "আরেকটা পোস্ট বানাও ক্লাব নিয়ে",
              FakeGateway([{"action": "make_posts", "topic": "ক্লাব", "message": "২৮টি ক্লাব"}]), brand_id="su")
    assert out["brand_id"] == "su"


def test_short_approval_needs_no_model(seeded):
    job_id, (did,) = make_job_with_posts(seeded)
    out = run(seeded, "সেভ করো", NoModel(), job_id=job_id, deliverable_id=did)
    assert out["action"] == "approve"
    assert seeded.execute("SELECT status FROM deliverable WHERE id=?", (did,)).fetchone()[0] == "approved"


def test_pick_a_post_by_number(seeded):
    job_id, dids = make_job_with_posts(seeded, n=2)
    run(seeded, "২ নম্বরটা সেভ করো", NoModel(), job_id=job_id)
    status = dict(seeded.execute("SELECT id, status FROM deliverable WHERE job_id=?", (job_id,)).fetchall())
    assert status[dids[1]] == "approved" and status[dids[0]] == "pending_review"


def test_save_all(seeded):
    job_id, dids = make_job_with_posts(seeded, n=2)
    out = run(seeded, "সবগুলো সেভ করো", NoModel(), job_id=job_id)
    assert {r[0] for r in seeded.execute("SELECT status FROM deliverable WHERE job_id=?", (job_id,))} == {"approved"}
    assert "২" in out["reply"]


def test_which_post_is_asked_when_unclear(seeded):
    job_id, dids = make_job_with_posts(seeded, n=2)
    out = run(seeded, "সেভ করো", NoModel(), job_id=job_id)
    assert out["action"] == "ask" and "নম্বর" in out["reply"]
    assert run(seeded, "সেভ করো", NoModel())["action"] == "ask"


def test_edit_in_plain_words_rewrites_and_rerenders(seeded):
    job_id, (did,) = make_job_with_posts(seeded)
    gw = FakeGateway([{"action": "edit_text", "edit": {"headline": "ভর্তি চলছে, আজই আবেদন করো"}}])
    out = run(seeded, "হেডলাইনটা ছোট করো", gw, job_id=job_id, deliverable_id=did)
    assert out["action"] == "edit_text"
    row = seeded.execute("SELECT status, spec FROM deliverable WHERE id=?", (did,)).fetchone()
    assert row["status"] in ("editing", "generating") and json.loads(row["spec"])["headline"] == "ভর্তি চলছে, আজই আবেদন করো"
    assert "CURRENT POST" in gw.calls[0]["built"].messages[1]["content"]


def test_new_picture_needs_no_model(seeded):
    job_id, (did,) = make_job_with_posts(seeded)
    out = run(seeded, "ছবি বদলাও", NoModel(), job_id=job_id, deliverable_id=did)
    assert out["action"] == "new_picture"
    assert seeded.execute("SELECT COUNT(*) FROM task WHERE deliverable_id=? AND type='image.background'"
                          " AND status='queued'", (did,)).fetchone()[0] == 1


def test_brand_settings_change_by_command(seeded):
    b = profile.create_simple(seeded, "Green Leaf Cafe")
    gw = FakeGateway([{"action": "brand_update", "brand": "Green Leaf Cafe",
                       "brand_changes": {"primary": "#1E8449", "footer": "greenleaf.com.bd"}}])
    out = run(seeded, "Green Leaf Cafe-এর রং সবুজ করো, ফুটারে greenleaf.com.bd", gw)
    after = profile.get(seeded, b.id)
    assert out["action"] == "brand_update" and after.visual.colors.primary == "#1E8449"
    assert after.visual.footer == "greenleaf.com.bd"


def test_the_model_is_offered_the_privacy_setting(seeded):
    gw = FakeGateway([{"action": "brand_update", "brand": "SU", "brand_changes": {}}])
    run(seeded, "SU-এর সব তথ্য গোপন রাখো", gw)  # not caught by the privacy rules, so the model decides
    assert "data_policy" in str(gw.calls[0]["built"])


@pytest.mark.parametrize("policy, says", [("hosted_images", "এই ল্যাপটপেই"), ("local_only", "কিছুই অনলাইনে যাবে না"),
                                          ("hosted_all", "Cloudflare")])
def test_a_brands_privacy_changes_by_command_and_the_reply_says_what_it_means(seeded, policy, says):
    b = profile.create_simple(seeded, "Green Leaf Cafe")
    gw = FakeGateway([{"action": "brand_update", "brand": "Green Leaf Cafe", "brand_changes": {"data_policy": policy}}])
    out = run(seeded, "Green Leaf Cafe-এর প্রাইভেসি বদলাও", gw)
    assert profile.get(seeded, b.id).data_policy == policy
    assert says in out["reply"]


def test_a_command_naming_a_private_brand_is_understood_on_this_laptop(seeded):
    b = profile.create_simple(seeded, "রহিম বেকারি")
    profile.update_simple(seeded, b.id, {"data_policy": "hosted_images"})
    profile.create_simple(seeded, "Green Leaf Cafe")
    answer = {"action": "make_posts", "brand": "", "topic": "কেক", "message": "নতুন কেক", "cta": "অর্ডার করুন"}
    private, open_ = FakeGateway([answer]), FakeGateway([answer])
    run(seeded, "রহিম বেকারির নতুন কেকের পোস্ট বানাও", private)
    run(seeded, "Green Leaf Cafe-এর নতুন কফির পোস্ট বানাও", open_)
    assert private.calls[0]["allow_hosted"] is False
    assert open_.calls[0]["allow_hosted"] is True


@pytest.mark.parametrize("text, policy", [
    ("রহিম বেকারির লেখা অনলাইনে পাঠিও না", "hosted_images"),
    ("রহিম বেকারির কোনো কিছুই অনলাইনে পাঠাবে না", "local_only"),
    ("রহিম বেকারির জন্য আবার অনলাইন ব্যবহার করতে পারো", "hosted_all"),
    ("রহিম বেকারির লেখা ল্যাপটপেই রাখো", "hosted_images"),
    ("Don't send anything online for রহিম বেকারি", "local_only"),
])
def test_privacy_commands_need_no_model(seeded, text, policy):
    b = profile.create_simple(seeded, "রহিম বেকারি")
    profile.update_simple(seeded, b.id, {"data_policy": "local_only" if policy == "hosted_all" else "hosted_all"})
    out = run(seeded, text, NoModel())
    assert out["action"] == "brand_update" and profile.get(seeded, b.id).data_policy == policy


@pytest.mark.parametrize("text", ["অনলাইন কোর্সের ভর্তির পোস্ট বানাও", "সেভ করো", "অনলাইনে ভর্তি চলছে, ফর্ম পাঠাতে বলো, পোস্ট বানাও"])
def test_posts_about_online_things_are_not_privacy_commands(text):
    assert command.match_privacy(text) is None


def test_a_privacy_command_without_a_brand_asks_which(seeded):
    out = run(seeded, "লেখা অনলাইনে পাঠিও না", NoModel())
    assert out["action"] == "ask" and "কোন ব্র্যান্ড" in out["reply"]


def test_unclear_command_asks_back(seeded):
    out = run(seeded, "এটা", FakeGateway([{"action": "unclear", "reply": "কী বানাতে চান, বলবেন?"}]))
    assert out == {**out, "action": "ask", "reply": "কী বানাতে চান, বলবেন?"} and not out.get("job_id")


def test_a_brief_the_guardrails_refuse_is_explained(seeded):
    gw = FakeGateway([{"action": "make_posts", "brand": "SU", "topic": "ভর্তি",
                       "message": "100% job placement নিশ্চিত", "cta": "আজই আবেদন করো"}])
    out = run(seeded, "SU-র পোস্ট বানাও: 100% job placement নিশ্চিত", gw)
    assert out["action"] == "ask" and not out.get("job_id") and "100% job placement" in out["reply"]


def test_a_garbled_model_answer_asks_to_rephrase(seeded):
    out = run(seeded, "কিছু একটা কর", FakeGateway(["not json at all"]))
    assert out["action"] == "ask" and out["reply"]


def test_same_command_id_does_not_start_two_jobs(seeded):
    answer = {"action": "make_posts", "topic": "ঈদ", "message": "ঈদ মোবারক"}
    first = command.handle(seeded, "ঈদের পোস্ট", command.Focus(), FakeGateway([answer]),
                           ContextManager(tokenizer_path=None), command_id="c-1")
    again = command.handle(seeded, "ঈদের পোস্ট", command.Focus(), FakeGateway([answer]),
                           ContextManager(tokenizer_path=None), command_id="c-1")
    assert first["job_id"] == again["job_id"]
    assert seeded.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 1


def test_command_endpoint(client, conn, monkeypatch):
    from harness.api import routes_command
    monkeypatch.setattr(routes_command, "make_gateway",
                        lambda c: FakeGateway([{"action": "make_posts", "topic": "ঈদ", "message": "ঈদ মোবারক"}]))
    monkeypatch.setattr(routes_command, "make_context", lambda: ContextManager(tokenizer_path=None))
    r = client.post("/command", json={"text": "ঈদের পোস্ট বানাও", "command_id": "c-9"})
    assert r.status_code == 200, r.text
    assert r.json()["action"] == "make_posts" and r.json()["job_id"]
    assert client.post("/command", json={"text": "  "}).status_code == 422


def test_a_brand_the_command_does_not_name_is_ignored(seeded):
    gw = FakeGateway([{"action": "make_posts", "brand": "Sonargaon University", "topic": "Eid", "message": "Eid Mubarak",
                       "language": "en"}])
    assert run(seeded, "ঈদের শুভেচ্ছা পোস্ট বানাও ইংরেজিতে", gw)["brand_id"] == "general"


def test_a_brand_named_in_an_inflected_form_is_kept(seeded):
    gw = FakeGateway([{"action": "make_posts", "brand": "Sonargaon University", "topic": "ক্লাব",
                       "message": "২৮টি ক্লাবে যোগ দাও"}])
    assert run(seeded, "সোনারগাঁওয়ের ক্লাবগুলো নিয়ে একটা পোস্ট", gw)["brand_id"] == "su"


def test_an_edit_that_changes_nothing_says_so_and_does_not_rerender(seeded):
    job_id, (did,) = make_job_with_posts(seeded)
    current = json.loads(seeded.execute("SELECT spec FROM deliverable WHERE id=?", (did,)).fetchone()[0])["headline"]
    out = run(seeded, "হেডলাইন ছোট করো", FakeGateway([{"action": "edit_text", "edit": {"headline": current}}]),
              job_id=job_id, deliverable_id=did)
    assert out["action"] == "ask" and "বদলানোর" in out["reply"]
    assert seeded.execute("SELECT status FROM deliverable WHERE id=?", (did,)).fetchone()[0] == "pending_review"


def test_unbranded_reply_reads_naturally(seeded):
    out = run(seeded, "ঈদের পোস্ট বানাও", FakeGateway([{"action": "make_posts", "topic": "ঈদ", "message": "ঈদ মোবারক"}]))
    assert out["reply"].startswith("ব্র্যান্ড ছাড়া ১টা পোস্ট বানাচ্ছি")
