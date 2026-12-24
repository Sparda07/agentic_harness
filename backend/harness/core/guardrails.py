"""Guardrail Engine: checks at the input, plan, tool and output checkpoints.

Outcomes: pass, block, repair, warn. Every non-pass result can be recorded as a
GUARDRAIL_EVENT. A crashing blocking rule counts as block (fail closed); a
crashing warning rule counts as warn.
"""
from __future__ import annotations

import re
import unicodedata
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from pydantic import BaseModel

from harness import db, filestore, settings
from harness.models import CampaignBrief, ContentPlan

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
DOMAIN = re.compile(r"(?:https?://)?(?:www\.)?((?:[a-z0-9-]+\.)+(?:com|bd|org|net|edu|info|io|gov))(?:/\S*)?", re.I)
PRICE = re.compile(r"(৳|\btk\b|\btaka\b|\bbdt\b|\$)\s*\d|\d[\d,]*\s*(৳|tk\b|taka\b|bdt\b|টাকা)", re.I)
PHONE = re.compile(r"\d{7,}")
DATE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b")


@dataclass
class Result:
    outcome: str  # pass | block | repair | warn
    rule: str
    evidence: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.outcome == "pass"


def _pass(rule: str) -> Result:
    return Result("pass", rule)


def _is_bangla(ch: str) -> bool:
    return "\u0980" <= ch <= "\u09ff"


def _ascii(word: str) -> bool:
    return all(ord(c) < 128 for c in word)


BN_LETTER = "[\u0980-\u09FF]"
# Case endings that keep a banned Bangla word the same word: ছাড়ে, ছাড়ের, ছাড়ও. Anything else after it
# (ছাড়া "except", এছাড়াও) is a different word.
BN_SUFFIXES = ["েরও", "ের", "েই", "ে", "ও", "ই", "টি", "টা", "গুলো", "এর", "এ", "য়"]


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _contains(text: str, word: str, whole: bool = False) -> bool:
    """Case-insensitive match. ASCII words match at a word start (or whole word). Bangla words match when
    followed by a word end or a case ending; both sides are normalised (ড় may be one or two code points)."""
    if not word:
        return False
    if _ascii(word):
        pattern = (r"(?<![A-Za-z0-9])" + re.escape(word) + (r"(?![A-Za-z0-9])" if whole else "")) if word[0].isalnum() else re.escape(word)
        return re.search(pattern, text, re.I) is not None
    text, word = _nfc(text).lower(), _nfc(word).lower()
    if not re.search(BN_LETTER + "$", word):
        return word in text
    endings = "|".join(re.escape(_nfc(x)) for x in BN_SUFFIXES)
    return re.search(re.escape(word) + f"(?:{endings})?(?!{BN_LETTER})", text) is not None


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUMBER.findall(text.translate(BN_DIGITS))}


def _domains(text: str) -> set[str]:
    return {m.group(1).lower() for m in DOMAIN.finditer(text)}


def _plain(value: Any) -> dict:
    if isinstance(value, BaseModel):
        return value.model_dump()
    return dict(value or {})


# --- plan rules (module-level so they can be replaced in tests) ---------------

def _rule_locked_text(plan: ContentPlan, brief: CampaignBrief, cfg: dict, qc: dict) -> Result:
    copy = " ".join(" ".join(d.copy_fields().values()) for d in plan.deliverables)
    missing = [t for t in brief.locked_text if t not in copy]
    return Result("repair", "locked_text_exact", {"missing": missing}) if missing else _pass("locked_text_exact")


def _rule_slot_lengths(plan: ContentPlan, brief: CampaignBrief, cfg: dict, qc: dict) -> Result:
    limits = cfg.get("slot_limits", {})
    platforms = cfg.get("platforms", {})
    problems = []
    for d in plan.deliverables:
        for slot, limit in limits.items():
            value = getattr(d, slot, "")
            if len(value) > limit:
                problems.append({"deliverable": d.id, "field": slot, "length": len(value), "limit": limit})
        caption_max = min(platforms.get(pf, {}).get("caption_max", 10**9) for pf in d.all_platforms())
        hashtags_max = min(platforms.get(pf, {}).get("hashtags_max", 10**9) for pf in d.all_platforms())
        if len(d.caption) > caption_max:
            problems.append({"deliverable": d.id, "field": "caption", "length": len(d.caption), "limit": caption_max})
        if len(d.hashtags) > hashtags_max:
            problems.append({"deliverable": d.id, "field": "hashtags", "length": len(d.hashtags), "limit": hashtags_max})
    return Result("repair", "slot_lengths", {"problems": problems}) if problems else _pass("slot_lengths")


def _rule_bangla_share(plan: ContentPlan, brief: CampaignBrief, cfg: dict, qc: dict) -> Result:
    low = []
    for d in plan.deliverables:
        if d.language != "bn":
            continue
        text = " ".join(d.copy_fields().values())
        letters = [c for c in text if (c.isalpha() or _is_bangla(c)) and not c.isdigit()]
        if not letters:
            continue
        share = sum(1 for c in letters if _is_bangla(c)) / len(letters)
        if share < cfg.get("bangla_min_share", 0.6):
            low.append({"deliverable": d.id, "share": round(share, 2)})
    return Result("repair", "bangla_share", {"low": low, "min": cfg.get("bangla_min_share", 0.6)}) if low else _pass("bangla_share")


def _copy_text(plan: ContentPlan) -> str:
    return " ".join(" ".join(d.copy_fields().values()) + " " + " ".join(d.hashtags) for d in plan.deliverables)


def _rule_banned_words(plan: ContentPlan, brief: CampaignBrief, cfg: dict, qc: dict) -> Result:
    words = list(cfg.get("banned_words", [])) + list(qc.get("banned_words", []))
    text = _copy_text(plan)
    found = [w for w in words if _contains(text, w)]
    return Result("repair", "banned_words", {"found": found}) if found else _pass("banned_words")


def _rule_claims(plan: ContentPlan, brief: CampaignBrief, cfg: dict, qc: dict) -> Result:
    allowed = {a.lower() for a in qc.get("allowed_claims", [])}
    text = _copy_text(plan).translate(BN_DIGITS)
    found = []
    for claim in cfg.get("claims_blocked", []):
        if claim.lower() in allowed:
            continue
        probe = claim.translate(BN_DIGITS)
        if _contains(text, probe, whole=True):
            found.append(claim)
    return Result("repair", "claims_policy", {"found": found}) if found else _pass("claims_policy")


def _corpus(brief: CampaignBrief, qc: dict) -> str:
    parts = [brief.product, brief.audience, brief.message, brief.cta, brief.tone or "", *brief.locked_text,
             *qc.get("facts", []), *qc.get("brand_names", [])]
    return " ".join(parts)


def _rule_no_new_facts(plan: ContentPlan, brief: CampaignBrief, cfg: dict, qc: dict) -> Result:
    corpus = _corpus(brief, qc)
    text = _copy_text(plan)
    unknown_numbers = sorted(_numbers(text) - _numbers(corpus))
    known_domains = _domains(corpus)
    unknown_domains = sorted(d for d in _domains(text) if d not in known_domains)
    unknown = unknown_numbers + unknown_domains
    return Result("repair", "no_new_facts", {"unknown": unknown}) if unknown else _pass("no_new_facts")


def _rule_image_prompt(plan: ContentPlan, brief: CampaignBrief, cfg: dict, qc: dict) -> Result:
    must = cfg.get("image_prompt_must_contain", "no text")
    problems = []
    for d in plan.deliverables:
        if d.visual_source != "ai_scene":
            continue
        p = d.image_prompt
        names = [n for n in qc.get("brand_names", []) if _contains(p, n, whole=True)]
        if names:
            problems.append({"deliverable": d.id, "brand_names": names})
        if PRICE.search(p) or PHONE.search(p.translate(BN_DIGITS)):
            problems.append({"deliverable": d.id, "price_or_phone": True})
        if must.lower() not in p.lower():
            problems.append({"deliverable": d.id, "missing": must})
    return Result("repair", "image_prompt_clean", {"problems": problems}) if problems else _pass("image_prompt_clean")


class Guardrails:
    def __init__(self, conn: sqlite3.Connection, brand_snapshot: dict, rules: dict | None = None):
        self.conn = conn
        self.snapshot = brand_snapshot or {}
        self.qc = self.snapshot.get("qc_rules", {})
        cfg = dict(rules if rules is not None else settings.load_yaml("guardrails.yaml"))
        cfg.setdefault("platforms", settings.load_yaml("platform_limits.yaml").get("platforms", {}))
        self.cfg = cfg

    def _run(self, name: str, fn: Callable[..., Result], severity: str, *args) -> Result:
        try:
            return fn(*args)
        except Exception as exc:  # fail closed
            return Result("block" if severity == "blocking" else "warn", name, {"error": f"{type(exc).__name__}: {exc}"})

    # Checkpoint 1
    def check_input(self, brief: CampaignBrief) -> list[Result]:
        def logo() -> Result:
            # A brand without a logo shows its name in the logo chip, and the unbranded profile shows nothing.
            return _pass("logo_present")

        def banned() -> Result:
            words = self.qc.get("banned_words", [])
            text = " ".join([brief.product, brief.message, brief.cta, *brief.locked_text])
            hits = [w for w in words if _contains(text, w)]
            if hits:
                return Result("block", "banned_words_in_brief", {
                    "field": "message", "words": hits,
                    "message": f"This brand does not use: {', '.join(hits)}. Say it another way."})
            return _pass("banned_words_in_brief")

        def dates() -> Result:
            bad = []
            for text in brief.locked_text:
                for m in DATE.finditer(text.translate(BN_DIGITS)):
                    d, mth, y = (int(x) for x in m.groups())
                    try:
                        datetime(y, mth, d)
                    except ValueError:
                        bad.append(m.group(0))
            if bad:
                return Result("block", "locked_text_dates", {"field": "locked_text", "message": f"Invalid date: {', '.join(bad)}"})
            return _pass("locked_text_dates")

        return [self._run("logo_present", logo, "blocking"), self._run("banned_words_in_brief", banned, "blocking"),
                self._run("locked_text_dates", dates, "blocking")]

    # Checkpoint 2
    def check_plan(self, plan: ContentPlan, brief: CampaignBrief) -> list[Result]:
        rules = [
            ("locked_text_exact", _rule_locked_text), ("slot_lengths", _rule_slot_lengths),
            ("bangla_share", _rule_bangla_share), ("banned_words", _rule_banned_words),
            ("claims_policy", _rule_claims), ("no_new_facts", _rule_no_new_facts),
            ("image_prompt_clean", _rule_image_prompt),
        ]
        return [self._run(name, fn, "blocking", plan, brief, self.cfg, self.qc) for name, fn in rules]

    # Checkpoint 3
    def check_tool(self, spec, adapter: str | None, input: Any, usage: dict[str, tuple[float, float]]) -> Result:
        def run() -> Result:
            if not spec.usable():
                return Result("block", "tool_enabled", {"tool": spec.name})
            if adapter is not None and adapter not in spec.enabled_adapters():
                return Result("block", "adapter_enabled", {"tool": spec.name, "adapter": adapter})
            hosted = adapter in self.cfg.get("hosted_adapters", [])
            if hosted and self.snapshot.get("data_policy", "hosted_images") == "local_only":
                return Result("block", "data_policy", {"adapter": adapter, "policy": "local_only"})
            if hosted and adapter in usage:
                used, allocation = usage[adapter]
                if allocation and used >= self.cfg.get("quota_guard_share", 0.9) * allocation:
                    return Result("block", "quota_guard", {"adapter": adapter, "used": used, "allocation": allocation})
            for key, value in _plain(input).items():
                if isinstance(value, str) and key.endswith("path"):
                    try:
                        filestore.inside_data(value)
                    except filestore.PathOutsideData:
                        return Result("block", "paths_inside_data", {"field": key})
            return _pass("tool_check")

        return self._run("tool_check", run, "blocking")

    def record(self, job_id: str, results: list[Result], checkpoint: str,
               task_id: str | None = None, deliverable_id: str | None = None) -> None:
        for r in results:
            if r.outcome == "pass":
                continue
            self.conn.execute(
                "INSERT INTO guardrail_event(id, job_id, task_id, deliverable_id, checkpoint, rule, result, evidence, at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (db.new_id("g_"), job_id, task_id, deliverable_id, checkpoint, r.rule, r.outcome, db.dumps(r.evidence), db.now()),
            )

    # Checkpoint 5
    def override(self, job_id: str, deliverable_id: str, rule: str, reason: str) -> None:
        if not reason or not reason.strip():
            raise ValueError("Overriding a blocking result needs a written reason")
        self.conn.execute(
            "INSERT INTO guardrail_event(id, job_id, deliverable_id, checkpoint, rule, result, override_reason, at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (db.new_id("g_"), job_id, deliverable_id, "human", rule, "override", reason.strip(), db.now()),
        )


def errors_for_repair(results: list[Result]) -> list[dict]:
    return [{"rule": r.rule, **r.evidence} for r in results if r.outcome != "pass"]
