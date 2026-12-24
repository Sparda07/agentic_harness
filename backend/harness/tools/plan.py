"""Planning tools: plan.concepts, plan.details and plan.repair.

The model decides what to say. Code fixes the deliverable skeleton (id,
platforms, size, language, visual source), and the Guardrail Engine checks
every answer. Repairs: at most two per deliverable, then the manual plan form.
"""
from __future__ import annotations

import json
import re

from pydantic import ValidationError

from harness import db, filestore, settings
from harness.providers.cloudflare import strip_fences
from harness.core.context import PromptParts
from harness.core.guardrails import errors_for_repair
from harness.core.registry import TaskContext, tool
from harness.errors import InvalidOutput
from harness.models import CampaignBrief, Concept, ConceptSet, ContentPlan, ImageDeliverableSpec

LANGUAGE_NAMES = {"bn": "Bangla (Bengali script)", "en": "English"}
COPY_KEYS = ["headline", "subline", "cta", "caption", "hashtags", "image_prompt", "negative_prompt"]

CONCEPT_SCHEMA = {
    "type": "object",
    "properties": {
        "concepts": {"type": "array", "minItems": 3, "maxItems": 3, "items": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "hook": {"type": "string"}, "idea": {"type": "string"}},
            "required": ["title", "hook", "idea"]}},
        "chosen": {"type": "integer", "minimum": 0, "maximum": 2},
    },
    "required": ["concepts", "chosen"],
}
COPY_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"}, "subline": {"type": "string"}, "cta": {"type": "string"},
        "caption": {"type": "string"}, "hashtags": {"type": "array", "items": {"type": "string"}},
        "image_prompt": {"type": "string"}, "negative_prompt": {"type": "string"},
    },
    "required": COPY_KEYS,
}
CONCEPT_SHAPE = 'Output JSON: {"concepts": [{"title": "", "hook": "", "idea": ""} x3], "chosen": 0}'
COPY_SHAPE = ('Output JSON: {"headline": "", "subline": "", "cta": "", "caption": "", "hashtags": [""], '
              '"image_prompt": "", "negative_prompt": ""}')


def skeletons(brief: CampaignBrief) -> list[dict]:
    """One deliverable per post and language, exported for every platform in the brief."""
    limits = settings.load_yaml("platform_limits.yaml").get("platforms", {})
    first = brief.platforms[0]
    size = (limits.get(first, {}).get("sizes") or ["1080x1350"])[0]
    extra = {**({"story": True} if brief.story else {}), **({"template_id": brief.template_id} if brief.template_id else {})}
    base = {"platform": first, "platforms": list(brief.platforms), "size": size, "visual_source": brief.visual_source}
    out = []
    if brief.carousel:  # one carousel per language, its slides in order
        for lang in brief.languages():
            for k in range(1, brief.carousel + 1):
                out.append({"id": f"slide{k}_{lang}", **base, "language": lang, "slide": k, "slides": brief.carousel,
                            **extra})
        return out
    for n in range(1, brief.post_count + 1):
        for lang in brief.languages():
            out.append({"id": f"post{n}_{lang}", **base, "language": lang, **extra})
    return out


def slide_part(sk: dict, earlier: list[str]) -> str:
    """What a carousel slide is for, so the slides tell one story without repeating each other."""
    k, n = sk.get("slide") or 0, sk.get("slides") or 0
    if not (k and n):
        return ""
    if k == 1:
        part = "the hook that makes people swipe. Write the caption and hashtags for the whole carousel here"
    elif k == n:
        part = "the call to action. Leave caption and hashtags empty"
    else:
        part = f"one key point of the message (point {k - 1} of {n - 2}). Leave caption and hashtags empty"
    said = (" Earlier slides said: " + " | ".join(earlier) + ". Use a new headline and a new subline.") if earlier else ""
    return f"\nCAROUSEL: this is slide {k} of {n}: {part}.{said}"


def _rules_text(snapshot: dict) -> str:
    llm, qc = snapshot.get("llm_pack", {}), snapshot.get("qc_rules", {})
    cfg = settings.load_yaml("guardrails.yaml")
    lines = [f"BRAND: {llm.get('brand', '')}. {llm.get('description', '')}"]
    if llm.get("facts"):
        lines.append("FACTS (with the brief, the only source of numbers, dates, phones and web addresses): "
                     + "; ".join(llm["facts"]))
    avoid = list(dict.fromkeys([*qc.get("banned_words", []), *cfg.get("banned_words", [])]))
    if avoid:
        lines.append("AVOID words: " + ", ".join(avoid))
    blocked = [c for c in cfg.get("claims_blocked", []) if c not in qc.get("allowed_claims", [])]
    lines.append("BLOCKED CLAIMS: " + ", ".join(blocked))
    if llm.get("do"):
        lines.append("DO: " + "; ".join(llm["do"]))
    if llm.get("dont"):
        lines.append("DON'T: " + "; ".join(llm["dont"]))
    if llm.get("required_lines"):
        lines.append("REQUIRED LINES: " + "; ".join(llm["required_lines"]))
    return "\n".join(lines)


def _brief_text(brief: CampaignBrief) -> str:
    locked = "\n".join(f"- {t}" for t in brief.locked_text) or "- (none)"
    return (
        "BRIEF\n<data>\n"
        f"Product or service: {brief.product}\nObjective: {brief.objective}\nAudience: {brief.audience}\n"
        f"Platforms: {', '.join(brief.platforms)}\nMessage: {brief.message}\nCall to action: {brief.cta}\n"
        + (f"Tone: {brief.tone}\n" if brief.tone else "")
        + f"</data>\nLOCKED TEXT (use exactly):\n{locked}"
    )


def _parts(ctx: TaskContext, brief: CampaignBrief, system_schema: str, task_slice: str) -> PromptParts:
    llm = ctx.brand_snapshot.get("llm_pack", {})
    examples = "\n".join(f"Example ({e.get('language')}): {e.get('text', '')}" for e in llm.get("examples", []))
    feedback = "\n".join(f"Reviewer note: {n}" for n in llm.get("feedback", []))
    return PromptParts(
        system_schema=system_schema, brief=_brief_text(brief), rules=_rules_text(ctx.brand_snapshot),
        task_slice=task_slice, examples=("APPROVED EXAMPLES\n" + examples) if examples else "",
        feedback=feedback, voice_detail=f"VOICE: {llm.get('voice_detail', '')}" if llm.get("voice_detail") else "",
        voice_line=llm.get("voice_line", ""),
    )


def _json(content: str) -> dict:
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
    return json.loads(strip_fences(content))


def _ask(ctx: TaskContext, template: str, parts: PromptParts, schema: dict, suffix: str = "") -> dict | str:
    """One stateless model call through the Context Manager and the Model Gateway."""
    cm, gw = ctx.extra["context"], ctx.extra["gateway"]
    built = cm.build("planner", template, parts)
    name = f"prompt{suffix}.json"
    cm.save(built, ctx.task_dir)
    if suffix:
        (ctx.task_dir / "prompt.json").replace(ctx.task_dir / name)
    ref = str((ctx.task_dir / name).relative_to(settings.DATA)) if ctx.task_dir.is_relative_to(settings.DATA) else name
    hosted = (ctx.brand_snapshot or {}).get("data_policy") == "hosted_all"  # text may leave the laptop
    result = gw.chat("planner", built, schema=schema, task_id=ctx.task_id, prompt_ref=ref, allow_hosted=hosted)
    filestore.write_atomic(ctx.task_dir / f"answer{suffix}.json", result.content.encode("utf-8"))
    try:
        return _json(result.content)
    except json.JSONDecodeError:
        return result.content


@tool("plan.concepts")
def plan_concepts(ctx: TaskContext, input: dict) -> dict:
    brief = CampaignBrief.model_validate(input["brief"])
    langs = " and ".join(LANGUAGE_NAMES[lang] for lang in brief.languages())
    parts = _parts(ctx, brief, CONCEPT_SHAPE, f"TASK: write 3 concepts. Hooks in {langs}.")
    errors: list = []
    for attempt in range(1 + settings.load_yaml("guardrails.yaml").get("max_repairs", 2)):
        if attempt:
            parts = PromptParts(system_schema=CONCEPT_SHAPE, brief="ERRORS: " + json.dumps(errors, ensure_ascii=False),
                                rules=_rules_text(ctx.brand_snapshot), task_slice="FAULTY OUTPUT:\n" + str(answer)[:2000])
        answer = _ask(ctx, "planner_concepts_v1" if not attempt else "planner_repair_v1", parts, CONCEPT_SCHEMA,
                      suffix="" if not attempt else f"_repair{attempt}")
        try:
            cs = ConceptSet.model_validate(answer if isinstance(answer, dict) else {})
            chosen = cs.concepts[min(cs.chosen, len(cs.concepts) - 1)]
            return {"concept": chosen.model_dump(), "concepts": [c.model_dump() for c in cs.concepts]}
        except ValidationError as exc:
            errors = [{"rule": "schema", "detail": e["msg"], "at": list(e["loc"])} for e in exc.errors()][:8]
    ctx.conn.execute("UPDATE job SET needs='plan_form' WHERE id=?", (ctx.job_id,))
    raise InvalidOutput("The model could not produce valid concepts after 2 repairs")


def _upstream(ctx: TaskContext, task_type: str) -> dict:
    r = ctx.conn.execute(
        "SELECT output FROM task WHERE job_id=? AND type=? AND status='succeeded' ORDER BY updated_at DESC LIMIT 1",
        (ctx.job_id, task_type)).fetchone()
    return db.loads(r["output"]) if r else {}


def _merge(skeleton: dict, answer: dict) -> ImageDeliverableSpec:
    data = {k: answer.get(k) for k in COPY_KEYS if answer.get(k) is not None}
    if (skeleton.get("slide") or 0) > 1:  # a carousel has one caption, on its first slide
        data.pop("caption", None)
        data.pop("hashtags", None)
    if isinstance(data.get("hashtags"), str):
        data["hashtags"] = data["hashtags"].split()
    return ImageDeliverableSpec.model_validate({**data, **skeleton})


@tool("plan.details")
def plan_details(ctx: TaskContext, input: dict) -> dict:
    brief = CampaignBrief.model_validate(input["brief"])
    concept = Concept.model_validate(_upstream(ctx, "plan.concepts").get("concept")
                                     or {"title": brief.product[:100], "hook": brief.message[:180], "idea": brief.message[:280]})
    guard = ctx.extra["guardrails"]
    max_repairs = settings.load_yaml("guardrails.yaml").get("max_repairs", 2)
    specs: list[ImageDeliverableSpec] = []
    for sk in input["skeletons"]:
        task_slice = (f"CONCEPT: {concept.title} — {concept.hook} — {concept.idea}\n"
                      f"DELIVERABLE: {json.dumps(sk, ensure_ascii=False)}\n"
                      f"Write headline, subline, cta and caption in {LANGUAGE_NAMES[sk['language']]}."
                      + slide_part(sk, [" / ".join(t for t in (x.headline, x.subline) if t)
                                        for x in specs if x.slides and x.language == sk["language"]]))
        parts = _parts(ctx, brief, COPY_SHAPE, task_slice)
        answer = _ask(ctx, "planner_details_v1", parts, COPY_SCHEMA, suffix=f"_{sk['id']}")
        spec = None
        for attempt in range(max_repairs + 1):
            errors: list = []
            try:
                spec = _merge(sk, answer if isinstance(answer, dict) else {})
                results = guard.check_plan(ContentPlan(concept=concept, deliverables=[spec]), brief)
                failing = [r for r in results if r.outcome != "pass"]
                guard.record(ctx.job_id, failing, "plan", task_id=ctx.task_id)
                if not failing:
                    break
                errors = errors_for_repair(failing)
            except ValidationError as exc:
                errors = [{"rule": "schema", "detail": e["msg"], "at": list(e["loc"])} for e in exc.errors()][:8]
            spec = None
            if attempt == max_repairs:
                break
            faulty = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
            repair = PromptParts(system_schema=COPY_SHAPE, brief="ERRORS: " + json.dumps(errors, ensure_ascii=False),
                                 rules=_rules_text(ctx.brand_snapshot), task_slice="FAULTY OUTPUT:\n" + faulty[:3000])
            answer = _ask(ctx, "planner_repair_v1", repair, COPY_SCHEMA, suffix=f"_{sk['id']}_repair{attempt + 1}")
        if spec is None:
            ctx.conn.execute("UPDATE job SET needs='plan_form' WHERE id=?", (ctx.job_id,))
            raise InvalidOutput(f"Plan for {sk['id']} still failed its checks after {max_repairs} repairs")
        specs.append(spec)
    return save_plan(ctx.conn, ctx.job_id, ContentPlan(concept=concept, deliverables=specs))


def deliverable_id(job_id: str, spec_id: str) -> str:
    """One fixed id per post, so a re-run of the plan updates the row instead of adding a second one."""
    return f"{job_id}-{spec_id}"


def save_plan(conn, job_id: str, plan: ContentPlan) -> dict:
    """Write plan.json and create (or refresh) one DELIVERABLE row per post (status generating)."""
    path = filestore.write_atomic(filestore.job_dir(job_id) / "plan.json",
                                  plan.model_dump_json(indent=2).encode("utf-8"))
    ids = []
    stamp = db.now()
    for spec in plan.deliverables:
        did = deliverable_id(job_id, spec.id)
        conn.execute(
            "INSERT INTO deliverable(id, job_id, kind, status, spec, created_at, updated_at) VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET spec=excluded.spec, status='generating', updated_at=excluded.updated_at",
            (did, job_id, "image", "generating", spec.model_dump_json(), stamp, stamp))
        ids.append(did)
    conn.execute("UPDATE job SET needs=NULL WHERE id=?", (job_id,))
    return {"deliverable_ids": ids, "plan_path": str(path)}


def build_fallback_plan(brief: CampaignBrief, sks: list[dict]) -> ContentPlan:
    """Prefilled manual plan form: template copy built from the brief."""
    concept = Concept(title=brief.product[:100], hook=brief.message[:180], idea=brief.message[:280])
    deliverables = [ImageDeliverableSpec.model_validate({
        **sk, "visual_source": "template_only", "headline": brief.message, "subline": "",
        "cta": brief.cta, "caption": brief.message if (sk.get("slide") or 0) <= 1 else "", "hashtags": [],
        "image_prompt": "", "negative_prompt": ""})
        for sk in sks]
    return ContentPlan(concept=concept, deliverables=deliverables)
