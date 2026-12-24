import json

import pytest

from harness import db, filestore
from harness.brand import context_builder, profile
from harness.core.context import ContextManager
from harness.core.guardrails import Guardrails
from harness.core.registry import TaskContext, load
from harness.errors import InvalidOutput, ModelUnavailable
from harness.models import CampaignBrief
from harness.tools import plan as plan_tools
from scripts import seed_su_brand
from tests.fakes import CONCEPTS, FakeGateway, copy
from tests.helpers import make_job

BRIEF = dict(brand_id="su", product="Undergraduate admission", objective="leads",
             audience="HSC graduates and parents", platforms=["facebook", "instagram"], language="bn",
             message="Spring 2027 admission is open", cta="আজই আবেদন করো")


@pytest.fixture
def ctx_for(conn):
    seed_su_brand.seed(conn, download_fonts=False)
    make_job(conn, brand_id="su")
    brief = CampaignBrief(**BRIEF)
    snap = context_builder.build_packs(profile.get(conn, "su"), brief, [])
    conn.execute("UPDATE job SET brand_snapshot=? WHERE id='j1'", (db.dumps(snap),))

    def make(gateway, task_type="plan.concepts", task_id="t1"):
        conn.execute("INSERT OR IGNORE INTO task(id, job_id, type, lane, status) VALUES (?,?,?,?,?)",
                     (task_id, "j1", task_type, "llm", "running"))
        return TaskContext(conn=conn, job_id="j1", task_id=task_id, deliverable_id=None, brand_snapshot=snap,
                           task_dir=filestore.task_dir("j1", task_id), spec=load(conn).get(task_type),
                           extra={"gateway": gateway, "context": ContextManager(tokenizer_path=None),
                                  "guardrails": Guardrails(conn, snap)})
    return make


def details_input():
    brief = CampaignBrief(**BRIEF)
    return {"brief": brief.model_dump(), "skeletons": plan_tools.skeletons(brief)}


def test_skeletons_one_per_post_and_language():
    sk = plan_tools.skeletons(CampaignBrief(**{**BRIEF, "language": "both", "post_count": 2}))
    assert [s["id"] for s in sk] == ["post1_bn", "post1_en", "post2_bn", "post2_en"]
    assert sk[0]["platforms"] == ["facebook", "instagram"] and sk[0]["size"] == "1080x1350"


def test_concepts_pick_chosen(ctx_for, conn):
    out = plan_tools.plan_concepts(ctx_for(FakeGateway([CONCEPTS])), {"brief": BRIEF})
    assert out["concept"]["title"] == "Dream big"
    assert (filestore.task_dir("j1", "t1") / "prompt.json").exists()


def test_valid_plan_creates_deliverables(ctx_for, conn):
    conn.execute("INSERT INTO task(id, job_id, type, lane, status, output) VALUES ('tc','j1','plan.concepts','llm','succeeded',?)",
                 (json.dumps({"concept": CONCEPTS["concepts"][1]}),))
    gw = FakeGateway([copy()])
    out = plan_tools.plan_details(ctx_for(gw, "plan.details", "t2"), details_input())
    assert len(out["deliverable_ids"]) == 1
    row = conn.execute("SELECT status, spec FROM deliverable").fetchone()
    spec = json.loads(row["spec"])
    assert row["status"] == "generating" and spec["id"] == "post1_bn" and spec["platforms"] == ["facebook", "instagram"]
    assert (filestore.job_dir("j1") / "plan.json").exists()


def test_model_cannot_change_skeleton_fields(ctx_for, conn):
    conn.execute("INSERT INTO task(id, job_id, type, lane, status, output) VALUES ('tc','j1','plan.concepts','llm','succeeded',?)",
                 (json.dumps({"concept": CONCEPTS["concepts"][1]}),))
    gw = FakeGateway([{**copy(), "size": "9999x9999", "visual_source": "template_only"}])
    plan_tools.plan_details(ctx_for(gw, "plan.details", "t2"), details_input())
    spec = json.loads(conn.execute("SELECT spec FROM deliverable").fetchone()[0])
    assert spec["size"] == "1080x1350" and spec["visual_source"] == "ai_scene"


def test_repair_called_with_errors_then_passes(ctx_for, conn):
    conn.execute("INSERT INTO task(id, job_id, type, lane, status, output) VALUES ('tc','j1','plan.concepts','llm','succeeded',?)",
                 (json.dumps({"concept": CONCEPTS["concepts"][1]}),))
    gw = FakeGateway([copy(subline="৫০% স্কলারশিপ"), copy()])
    plan_tools.plan_details(ctx_for(gw, "plan.details", "t2"), details_input())
    assert len(gw.calls) == 2
    repair_prompt = gw.calls[1]["built"].messages[1]["content"]
    assert "no_new_facts" in repair_prompt and "50" in repair_prompt
    assert gw.calls[1]["built"].template_version == "planner_repair_v1"
    events = conn.execute("SELECT rule, result FROM guardrail_event").fetchall()
    assert [(e["rule"], e["result"]) for e in events] == [("no_new_facts", "repair")]


def test_two_failed_repairs_need_plan_form(ctx_for, conn):
    conn.execute("INSERT INTO task(id, job_id, type, lane, status, output) VALUES ('tc','j1','plan.concepts','llm','succeeded',?)",
                 (json.dumps({"concept": CONCEPTS["concepts"][1]}),))
    bad = copy(headline="দেশের সেরা ক্যাম্পাস")
    gw = FakeGateway([bad, bad, bad])
    with pytest.raises(InvalidOutput):
        plan_tools.plan_details(ctx_for(gw, "plan.details", "t2"), details_input())
    assert len(gw.calls) == 3
    assert conn.execute("SELECT needs FROM job WHERE id='j1'").fetchone()[0] == "plan_form"
    assert conn.execute("SELECT COUNT(*) FROM deliverable").fetchone()[0] == 0


def test_unparseable_answer_is_repaired(ctx_for, conn):
    conn.execute("INSERT INTO task(id, job_id, type, lane, status, output) VALUES ('tc','j1','plan.concepts','llm','succeeded',?)",
                 (json.dumps({"concept": CONCEPTS["concepts"][1]}),))
    gw = FakeGateway(['{"headline": "broken', copy()])
    out = plan_tools.plan_details(ctx_for(gw, "plan.details", "t2"), details_input())
    assert len(out["deliverable_ids"]) == 1


def test_model_unavailable_propagates(ctx_for):
    with pytest.raises(ModelUnavailable):
        plan_tools.plan_concepts(ctx_for(FakeGateway(unavailable=True)), {"brief": BRIEF})


def test_fallback_plan_uses_brief_text():
    brief = CampaignBrief(**BRIEF)
    fb = plan_tools.build_fallback_plan(brief, plan_tools.skeletons(brief))
    d = fb.deliverables[0]
    assert d.headline == brief.message and d.cta == brief.cta and d.visual_source == "template_only"


@pytest.mark.parametrize("policy,hosted", [("hosted_all", True), ("hosted_images", False), ("local_only", False)])
def test_planner_may_use_the_hosted_model_only_when_the_brand_allows_text_out(ctx_for, conn, policy, hosted):
    ctx = ctx_for(FakeGateway([CONCEPTS]))
    ctx.brand_snapshot["data_policy"] = policy
    gw = ctx.extra["gateway"]
    plan_tools.plan_concepts(ctx, {"brief": BRIEF})
    assert gw.calls[0]["allow_hosted"] is hosted


# --- carousel, Story, design -------------------------------------------------------------------------------------

def test_a_carousel_is_one_set_of_numbered_slides():
    sk = plan_tools.skeletons(CampaignBrief(**{**BRIEF, "carousel": 3, "post_count": 2}))
    assert [s["id"] for s in sk] == ["slide1_bn", "slide2_bn", "slide3_bn"]
    assert [(s["slide"], s["slides"]) for s in sk] == [(1, 3), (2, 3), (3, 3)]


def test_a_one_slide_carousel_is_a_single_post():
    assert CampaignBrief(**{**BRIEF, "carousel": 1}).carousel == 0


def test_story_and_design_reach_every_post():
    sk = plan_tools.skeletons(CampaignBrief(**{**BRIEF, "story": True, "template_id": "post_bold"}))
    assert sk[0]["story"] is True and sk[0]["template_id"] == "post_bold"


def test_each_carousel_slide_is_told_its_part_and_only_the_first_has_the_caption(ctx_for, conn):
    conn.execute("INSERT INTO task(id, job_id, type, lane, status, output) VALUES ('tc','j1','plan.concepts','llm','succeeded',?)",
                 (json.dumps({"concept": CONCEPTS["concepts"][1]}),))
    brief = CampaignBrief(**{**BRIEF, "carousel": 3})
    gw = FakeGateway([copy(), copy(), copy()])
    plan_tools.plan_details(ctx_for(gw, "plan.details", "t2"), {"brief": brief.model_dump(),
                                                                "skeletons": plan_tools.skeletons(brief)})
    prompts = [" ".join(m["content"] for m in c["built"].messages) for c in gw.calls]
    assert "slide 1 of 3" in prompts[0] and "hook" in prompts[0]
    assert "slide 2 of 3" in prompts[1] and "slide 3 of 3" in prompts[2] and "call to action" in prompts[2]
    assert copy()["subline"] in prompts[1]  # later slides see what earlier ones said, so they do not repeat it
    specs = [json.loads(r[0]) for r in conn.execute("SELECT spec FROM deliverable ORDER BY id")]
    assert [s["slide"] for s in specs] == [1, 2, 3] and all(s["slides"] == 3 for s in specs)
    assert specs[0]["caption"] and specs[1]["caption"] == "" and specs[2]["hashtags"] == []
