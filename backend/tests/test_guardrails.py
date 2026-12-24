import pytest

from harness.core import guardrails as g
from harness.core.registry import load as load_registry
from harness.models import CampaignBrief, Concept, ContentPlan, ImageDeliverableSpec
from tests.helpers import make_job

SNAPSHOT = {
    "brand_id": "su",
    "data_policy": "hosted_images",
    "render_pack": {"logo_light": "logo.png"},
    "qc_rules": {
        "banned_words": ["ছাড়", "discount"],
        "allowed_claims": [],
        "facts": ["Hotline 16701", "su.edu.bd", "Estd. 2012", "21,000+ alumni"],
        "brand_names": ["Sonargaon University", "সোনারগাঁও", "SU"],
        "required_lines": [],
    },
}


def brief(**kw):
    base = dict(brand_id="su", product="Undergraduate admission", objective="leads",
                audience="HSC graduates and parents", platforms=["facebook"], language="bn",
                message="Spring 2027 admission is open", cta="আজই আবেদন করুন")
    base.update(kw)
    return CampaignBrief(**base)


def plan(**kw):
    d = dict(id="fb_1", platform="facebook", size="1080x1350", language="bn",
             headline="স্বপ্ন গড়ো সোনারগাঁওয়ে", subline="স্প্রিং ২০২৭ ভর্তি চলছে",
             cta="আজই আবেদন করুন", image_prompt="students on a sunny campus, photographic, no text",
             caption="নতুন অধ্যায় শুরু হোক এখানে। হটলাইন 16701", hashtags=["#SU"])
    d.update(kw)
    return ContentPlan(concept=Concept(title="Open doors", hook="নতুন শুরু", idea="students"),
                       deliverables=[ImageDeliverableSpec(**d)])


def failing(results):
    return {r.rule: r for r in results if r.outcome != "pass"}


@pytest.fixture
def guard(conn):
    make_job(conn)
    return g.Guardrails(conn, SNAPSHOT)


def test_clean_plan_passes(guard):
    assert failing(guard.check_plan(plan(), brief())) == {}


def test_bangla_share_low_repairs(guard):
    bad = plan(headline="Your dream starts here", subline="Admission open now", caption="Apply today")
    res = failing(guard.check_plan(bad, brief()))
    assert res["bangla_share"].outcome == "repair"


def test_banned_word_chhar_blocked(guard):
    res = failing(guard.check_plan(plan(subline="টিউশন ফিতে বিশেষ ছাড়"), brief()))
    assert res["banned_words"].outcome == "repair"
    assert "ছাড়" in res["banned_words"].evidence["found"]


def test_claim_sera_blocked_unless_allowed(conn):
    make_job(conn)
    res = failing(g.Guardrails(conn, SNAPSHOT).check_plan(plan(headline="দেশের সেরা ক্যাম্পাস"), brief()))
    assert "claims_policy" in res
    allowed = {**SNAPSHOT, "qc_rules": {**SNAPSHOT["qc_rules"], "allowed_claims": ["সেরা"]}}
    res2 = failing(g.Guardrails(conn, allowed).check_plan(plan(headline="দেশের সেরা ক্যাম্পাস"), brief()))
    assert "claims_policy" not in res2


def test_no_new_facts_flags_invented_number(conn):
    make_job(conn)
    invented = plan(subline="৫০% স্কলারশিপ পাবে সবাই")
    res = failing(g.Guardrails(conn, SNAPSHOT).check_plan(invented, brief()))
    assert res["no_new_facts"].outcome == "repair"
    assert "50" in res["no_new_facts"].evidence["unknown"]
    ok = failing(g.Guardrails(conn, SNAPSHOT).check_plan(invented, brief(locked_text=["50% scholarship"])))
    assert "no_new_facts" not in ok


def test_locked_text_missing(guard):
    res = failing(guard.check_plan(plan(), brief(locked_text=["আবেদনের শেষ তারিখ ১৫ জানুয়ারি"])))
    assert res["locked_text_exact"].outcome == "repair"


def test_image_prompt_with_brand_name(guard):
    res = failing(guard.check_plan(plan(image_prompt="Sonargaon University campus, no text"), brief()))
    assert res["image_prompt_clean"].outcome == "repair"
    res2 = failing(guard.check_plan(plan(image_prompt="students on a campus"), brief()))
    assert "no text" in str(res2["image_prompt_clean"].evidence)


def test_local_only_refuses_hosted_adapter(conn):
    make_job(conn)
    local = {**SNAPSHOT, "data_policy": "local_only"}
    spec = load_registry(conn).get("image.background")
    r = g.Guardrails(conn, local).check_tool(spec, "cloudflare_flux_schnell", {}, usage={})
    assert r.outcome == "block" and r.rule == "data_policy"
    assert g.Guardrails(conn, local).check_tool(spec, "template_background", {}, usage={}).outcome == "pass"


def test_quota_guard_at_90_percent(guard, conn):
    spec = load_registry(conn).get("image.background")
    r = guard.check_tool(spec, "cloudflare_flux_schnell", {}, usage={"cloudflare_flux_schnell": (9000, 10000)})
    assert r.outcome == "block" and r.rule == "quota_guard"
    ok = guard.check_tool(spec, "cloudflare_flux_schnell", {}, usage={"cloudflare_flux_schnell": (8900, 10000)})
    assert ok.outcome == "pass"


def test_tool_path_outside_data_blocked(guard, conn):
    spec = load_registry(conn).get("image.compose")
    r = guard.check_tool(spec, None, {"background_path": "C:/Windows/win.ini"}, usage={})
    assert r.outcome == "block" and r.rule == "paths_inside_data"


def test_crashing_blocking_rule_fails_closed(guard, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("rule crashed")
    monkeypatch.setattr(g, "_rule_locked_text", boom)
    res = failing(guard.check_plan(plan(), brief()))
    assert res["locked_text_exact"].outcome in ("block", "repair")
    assert "rule crashed" in res["locked_text_exact"].evidence["error"]


def test_override_requires_reason(guard):
    with pytest.raises(ValueError):
        guard.override("j1", "d1", "text_fits", "  ")
    guard.override("j1", "d1", "text_fits", "Checked by hand, fits on phone")


def test_non_pass_results_recorded(guard, conn):
    results = guard.check_plan(plan(headline="দেশের সেরা ক্যাম্পাস"), brief())
    guard.record("j1", results, "plan", task_id="t1")
    rows = conn.execute("SELECT checkpoint, rule, result FROM guardrail_event").fetchall()
    assert [(r["checkpoint"], r["rule"], r["result"]) for r in rows] == [("plan", "claims_policy", "repair")]


def test_input_check_needs_valid_dates_and_accepts_brands_without_logo(conn):
    make_job(conn)
    no_logo = {**SNAPSHOT, "render_pack": {"wordmark": "Green Leaf Cafe"}}
    res = failing(g.Guardrails(conn, no_logo).check_input(brief(locked_text=["Apply by 31/02/2027"])))
    assert "logo_present" not in res  # the brand name, or no mark at all, is shown instead
    assert res["locked_text_dates"].outcome == "block"


def test_input_check_refuses_the_brands_banned_words_in_the_brief(conn):
    make_job(conn)
    res = failing(g.Guardrails(conn, SNAPSHOT).check_input(brief(message="বিশেষ discount চলছে")))
    assert res["banned_words_in_brief"].outcome == "block"
    assert "discount" in res["banned_words_in_brief"].evidence["message"]


def test_bangla_banned_word_respects_word_end():
    from harness.core.guardrails import _contains
    assert _contains("বিশেষ ছাড়ে ভর্তি চলছে", "ছাড়") is True          # inflected: still the banned word
    assert _contains("বিশেষ ছাড়ের সুযোগ", "ছাড়") is True
    assert _contains("ভর্তি ফি ছাড়া আর কিছু লাগবে না", "ছাড়") is False  # "except": a different word
    assert _contains("এছাড়াও স্কলারশিপ আছে", "ছাড়") is False
    assert _contains("ডিসকাউন্ট!", "ডিসকাউন্ট") is True


def test_bangla_match_ignores_nukta_encoding():
    from harness.core.guardrails import _contains
    decomposed = "বিশেষ \u099b\u09be\u09a1\u09bc"          # ড + nukta
    assert _contains(decomposed, "বিশেষ \u099b\u09be\u09dc") is True  # precomposed ড়
