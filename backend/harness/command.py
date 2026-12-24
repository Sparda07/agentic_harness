"""The command box: one plain sentence (Bangla or English, typed or spoken) becomes one action.

Short, common commands ("সেভ করো", "ছবি বদলাও", "২ নম্বরটা সেভ করো") are matched by rules and need no model.
Everything else goes to the planner model once, which answers with an intent (JSON). The intent is then carried
out with the same functions the Studio's buttons use, so every guardrail, QC check and version rule still applies.
"""
from __future__ import annotations

import json
import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError, field_validator

from harness import db, filestore, orchestrator, settings
from harness.brand import profile
from harness.core.context import BriefTooLong, ContextManager, PromptParts
from harness.core.registry import ConfigError, RecipeError
from harness.errors import HarnessError, ModelUnavailable
from harness.models import CampaignBrief

ACTIONS = ["make_posts", "edit_text", "new_picture", "approve", "reject", "cancel", "status", "brand_update",
           "help", "unclear"]
PLATFORMS = {"facebook", "instagram", "linkedin"}
BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
BN_NUM = "০১২৩৪৫৬৭৮৯"
ORDINALS = {"প্রথম": 1, "প্রথমটা": 1, "দ্বিতীয়": 2, "দ্বিতীয়টা": 2, "তৃতীয়": 3, "তৃতীয়টা": 3,
            "first": 1, "second": 2, "third": 3}
CONTACT = re.compile(r"(\+?\d[\d\s\-]{6,}\d|[\w.-]+\.(?:com|net|org|bd|edu|io|co)(?:\.[a-z]{2})?\b|\S+@\S+)", re.I)

RULES: dict[str, set[str]] = {
    "approve": {"সেভ", "সেভ করো", "সেভ কর", "সেভ করুন", "ঠিক আছে", "ঠিকাছে", "অনুমোদন", "অনুমোদন দাও",
                "অনুমোদন করো", "ওকে", "ok", "okay", "save", "approve", "ফাইনাল", "চূড়ান্ত", "ভালো হয়েছে",
                "পারফেক্ট", "perfect", "done", "রেখে দাও", "লাইব্রেরিতে রাখো"},
    "new_picture": {"ছবি বদলাও", "ছবি পাল্টাও", "অন্য ছবি", "অন্য ছবি দাও", "নতুন ছবি", "নতুন ছবি দাও",
                    "আরেকটা ছবি", "ছবি বদল", "ছবি চেঞ্জ করো", "new picture", "new image", "change picture",
                    "change image", "another picture"},
    "reject": {"বাদ দাও", "বাদ", "রিজেক্ট", "reject", "পছন্দ হয়নি", "ডিলিট", "delete"},
    "cancel": {"থামাও", "থামো", "বন্ধ করো", "বাতিল", "বাতিল করো", "cancel", "stop"},
    "status": {"কী অবস্থা", "কি অবস্থা", "কতদূর", "কত দূর", "status", "হয়েছে", "হলো"},
    "help": {"সাহায্য", "help", "কী কী পারো", "কি কি পারো", "কী করতে পারো", "কি করতে পারো"},
}
FILLER = {"টা", "টি", "টাকে", "টাও", "এটা", "এইটা", "এটাও", "এটাকে", "পোস্ট", "পোস্টটা", "পোস্টটি", "নম্বর", "নম্বরটা",
          "নং", "নাম্বার", "নাম্বারটা", "সব", "সবগুলো", "সবগুলা", "সবই", "সবকটা", "all", "this", "it", "the", "post",
          "number", "no", "please", "প্লিজ", "একটু"}
ALL_WORDS = {"সব", "সবগুলো", "সবগুলা", "সবই", "সবকটা", "all"}

HELP = ("আমাকে এক লাইনে বলুন, যেমন:\n"
        "• \"সোনারগাঁও ইউনিভার্সিটির ভর্তির ২টা পোস্ট বানাও\"\n"
        "• \"রহিম বেকারির নতুন কেকের পোস্ট, ফোন 01712-345678\"\n"
        "• \"ঈদের শুভেচ্ছা পোস্ট বানাও\" (ব্র্যান্ড ছাড়া)\n"
        "• \"হেডলাইন ছোট করো\" · \"ছবি বদলাও\" · \"সেভ করো\" · \"২ নম্বরটা বাদ দাও\"\n"
        "• \"রহিম বেকারির রং লাল করো\" · লোগো দিতে 📎 চাপুন")

PRIVACY_REPLY = {
    "local_only": "এখন থেকে {name}-এর কিছুই অনলাইনে যাবে না: লেখা এই ল্যাপটপে তৈরি হবে (কয়েক মিনিট লাগে), "
                  "AI ছবির বদলে ব্র্যান্ডের রঙের ব্যাকগ্রাউন্ড থাকবে।",
    "hosted_images": "এখন থেকে {name}-এর লেখা এই ল্যাপটপেই তৈরি হবে (কয়েক মিনিট লাগে); "
                     "শুধু ছবির বর্ণনা Cloudflare-এ যাবে।",
    "hosted_all": "এখন থেকে {name}-এর লেখা ও ছবি দুটোই Cloudflare-এ তৈরি হবে, তাই দ্রুত হবে।",
}

SHAPE = """JSON SHAPE:
{"action": one of %s,
 "target": "" | "all" | "<post number>",
 "brand": "", "topic": "", "message": "", "cta": "", "audience": "", "tone": "",
 "objective": "" | "awareness" | "engagement" | "leads" | "sales" | "event_signups",
 "platforms": [ "facebook" | "instagram" | "linkedin" ], "language": "" | "bn" | "en" | "both", "count": 0,
 "picture": "" | "ai" | "template", "facts": [ "..." ],
 "edit": {"headline": "", "subline": "", "cta": "", "caption": ""},
 "brand_changes": {"name": "", "primary": "", "secondary": "", "accent": "", "footer": "", "add_facts": [],
                   "tone": "", "audience": "", "description": "",
                   "data_policy": "" | "local_only" | "hosted_images" | "hosted_all"},
 "reply": ""}""" % json.dumps(ACTIONS)

SCHEMA = {
    "type": "object", "required": ["action"],
    "properties": {
        "action": {"type": "string", "enum": ACTIONS}, "target": {"type": "string"}, "brand": {"type": "string"},
        "topic": {"type": "string"}, "message": {"type": "string"}, "cta": {"type": "string"},
        "audience": {"type": "string"}, "tone": {"type": "string"}, "objective": {"type": "string"},
        "platforms": {"type": "array", "items": {"type": "string"}}, "language": {"type": "string"},
        "count": {"type": "integer"}, "picture": {"type": "string"},
        "facts": {"type": "array", "items": {"type": "string"}},
        "edit": {"type": "object", "properties": {k: {"type": "string"} for k in ("headline", "subline", "cta", "caption")}},
        "brand_changes": {"type": "object"}, "reply": {"type": "string"},
    },
}


@dataclass
class Focus:
    """What the command box is looking at: the last job, the post picked in it, and its brand."""
    job_id: Optional[str] = None
    deliverable_id: Optional[str] = None
    brand_id: Optional[str] = None


class Edit(BaseModel):
    headline: str = ""
    subline: str = ""
    cta: str = ""
    caption: str = ""


class Intent(BaseModel):
    action: str = "unclear"
    target: str = ""
    brand: str = ""
    topic: str = ""
    message: str = ""
    cta: str = ""
    audience: str = ""
    tone: str = ""
    objective: str = ""
    platforms: list[str] = Field(default_factory=list)
    language: str = ""
    count: int = 0
    picture: str = ""
    facts: list[str] = Field(default_factory=list)
    edit: Edit = Field(default_factory=Edit)
    brand_changes: dict = Field(default_factory=dict)
    reply: str = ""

    @field_validator("count", mode="before")
    @classmethod
    def _count(cls, v):
        try:
            return int(str(v).translate(BN_DIGITS) or 0)
        except ValueError:
            return 0

    @field_validator("target", mode="before")
    @classmethod
    def _target(cls, v):
        return str(v if v is not None else "").translate(BN_DIGITS).strip()

    @field_validator("facts", "platforms", mode="before")
    @classmethod
    def _list(cls, v):
        if isinstance(v, str):
            return [v] if v.strip() else []
        return [str(x) for x in v or [] if str(x).strip()]

    @field_validator("brand", "topic", "message", "cta", "audience", "tone", "objective", "language", "picture",
                     "reply", mode="before")
    @classmethod
    def _text(cls, v):
        return "" if v is None else str(v).strip()


def _reply(action: str, text: str, **extra) -> dict:
    return {"action": action, "reply": text, **{k: v for k, v in extra.items() if v is not None}}


def _bn(n: int) -> str:
    return str(n).translate(str.maketrans("0123456789", BN_NUM))


def _detail(e: HTTPException) -> str:
    d = e.detail
    if isinstance(d, dict):
        if d.get("errors"):
            return "; ".join(x.get("message", "") for x in d["errors"])
        return d.get("message") or json.dumps(d, ensure_ascii=False)
    return str(d)


# --- rules ------------------------------------------------------------------------------------------------------

def _words(text: str) -> list[str]:
    t = unicodedata.normalize("NFC", text).casefold().translate(BN_DIGITS)
    t = re.sub(r"[।,!?.\"'“”‘’():;-]+", " ", t)
    return t.split()


def match_rule(text: str) -> tuple[str, str] | None:
    """(action, target) for short common commands, or None. Target: "", "all" or a post number."""
    words = _words(text)
    if not words or len(words) > 7:
        return None
    target = ""
    rest = []
    for w in words:
        m = re.fullmatch(r"(\d+)(?:টা|টি|নং|নম্বর|নম্বরটা|নাম্বার|নাম্বারটা)?", w)
        if m:
            target = m.group(1)
        elif w in ORDINALS:
            target = str(ORDINALS[w])
        elif w in ALL_WORDS:
            target = "all"
        elif w not in FILLER:
            rest.append(w)
    phrase = " ".join(rest)
    for action, phrases in RULES.items():
        if phrase in phrases:
            return action, target
    return None


ONLINE_WORDS = ("অনলাইন", "online", "ক্লাউড", "cloud", "ইন্টারনেট", "internet")
LAPTOP_WORDS = ("ল্যাপটপ", "laptop", "লোকাল", "local", "অফলাইন", "offline")
PRIVACY_VERBS = ("পাঠ", "ব্যবহার", "রাখ", "চালু", "বন্ধ", "যাবে", "যেতে", "send", "use", "keep", "allow", "stay", "turn")
NOT_WORDS = {"না", "নয়", "নাহ", "নেই", "বন্ধ", "not", "no", "never", "don", "dont", "off", "stop"}
ALL_OUT = ("কিছুই", "কোনো কিছু", "কোন কিছু", "সবকিছু", "সব কিছু", "ছবিও", "nothing", "anything", "everything",
           "picture", "image")
MAKE_WORDS = ("বানা", "make", "create")


def match_privacy(text: str) -> str | None:
    """The privacy setting a command asks for ("…লেখা অনলাইনে পাঠিও না"), or None. Decided by rules, so a privacy
    command needs no model and never leaves the laptop, even for a brand whose commands the local model reads."""
    words = _words(text)
    t = " ".join(words)
    online, laptop = any(w in t for w in ONLINE_WORDS), any(w in t for w in LAPTOP_WORDS)
    if not (online or laptop) or not any(v in t for v in PRIVACY_VERBS) or any(m in t for m in MAKE_WORDS):
        return None
    negated = bool(NOT_WORDS & set(words))
    keep_local = True if online and laptop else (negated if online else not negated)
    if not keep_local:
        return "hosted_all"
    return "local_only" if any(w in t for w in ALL_OUT) else "hosted_images"


def _set_privacy(conn, focus: Focus, text: str, policy: str) -> dict:
    brands = profile.named_in(conn, text)
    if not brands and focus.brand_id:
        brands = [b for b in [profile.get(conn, focus.brand_id)] if b]
    brands = [b for b in brands if b.id != profile.GENERAL_ID]
    if not brands:
        return _reply("ask", "কোন ব্র্যান্ডের কথা বলছেন? নামসহ বলুন, যেমন \"রহিম বেকারির লেখা অনলাইনে পাঠিও না\"।")
    for b in brands:
        profile.update_simple(conn, b.id, {"data_policy": policy})
    names = ", ".join(b.identity.brand_name for b in brands)
    return _reply("brand_update", PRIVACY_REPLY[policy].format(name=names),
                  brand_id=brands[0].id, brand_name=brands[0].identity.brand_name)


# --- targets ----------------------------------------------------------------------------------------------------

def _posts(conn, job_id: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id, status, spec FROM deliverable WHERE job_id=? AND status!='cancelled' ORDER BY rowid", (job_id,))]


def _job_of(conn, focus: Focus) -> Optional[str]:
    if focus.job_id:
        return focus.job_id
    if focus.deliverable_id:
        r = conn.execute("SELECT job_id FROM deliverable WHERE id=?", (focus.deliverable_id,)).fetchone()
        return r[0] if r else None
    return None


def _targets(conn, focus: Focus, target: str, wanted: tuple[str, ...] = ()) -> tuple[list[str], str]:
    """Post ids the command is about, or ([], question) when it is not clear which."""
    job_id = _job_of(conn, focus)
    if not job_id:
        return [], "কোন পোস্টের কথা বলছেন? আগে একটা পোস্ট বানান বা নিচ থেকে একটা পোস্ট বেছে নিন।"
    posts = _posts(conn, job_id)
    if not posts:
        return [], "এই কাজে এখনো কোনো পোস্ট তৈরি হয়নি; একটু পরে বলুন।"
    if target == "all":
        picked = [p["id"] for p in posts if not wanted or p["status"] in wanted]
        return picked, "" if picked else "এখন কোনো পোস্ট এই কাজের জন্য তৈরি নেই।"
    if target.isdigit():
        i = int(target)
        if 1 <= i <= len(posts):
            return [posts[i - 1]["id"]], ""
        return [], f"এই কাজে {_bn(len(posts))}টা পোস্ট আছে; কোন নম্বরটা?"
    if focus.deliverable_id and any(p["id"] == focus.deliverable_id for p in posts):
        return [focus.deliverable_id], ""
    if len(posts) == 1:
        return [posts[0]["id"]], ""
    return [], f"{_bn(len(posts))}টা পোস্টের মধ্যে কোনটা? যেমন বলুন \"১ নম্বরটা\" বা \"সবগুলো\"।"


# --- actions ----------------------------------------------------------------------------------------------------

def _approve(conn, focus: Focus, target: str) -> dict:
    from harness.api.routes_deliverables import Review, approve
    dids, question = _targets(conn, focus, target, wanted=("pending_review",))
    if not dids:
        return _reply("ask", question)
    done, problems = [], []
    for did in dids:
        try:
            approve(did, Review(), conn)
            done.append(did)
        except HTTPException as e:
            problems.append(_detail(e))
    if done and not problems:
        n = len(done)
        text = "সেভ হয়েছে, লাইব্রেরিতে পাবেন।" if n == 1 else f"{_bn(n)}টা পোস্ট সেভ হয়েছে, লাইব্রেরিতে পাবেন।"
        return _reply("approve", text, deliverable_id=done[0] if n == 1 else None)
    hint = (" লেখা ঠিক করতে বলুন (যেমন \"হেডলাইন ছোট করো\") বা \"ছবি বদলাও\"; জোর করে রাখতে চাইলে বিস্তারিত পেজ থেকে কারণ লিখে অনুমোদন দিন।"
            if any("blocking" in p.lower() for p in problems) else "")
    saved = f"{_bn(len(done))}টা সেভ হয়েছে। " if done else ""
    return _reply("ask", f"{saved}সেভ করা গেল না: {problems[0]}.{hint}")


def _reject(conn, focus: Focus, target: str) -> dict:
    from harness.api.routes_deliverables import Review, reject
    dids, question = _targets(conn, focus, target)
    if not dids:
        return _reply("ask", question)
    for did in dids:
        try:
            reject(did, Review(), conn)
        except HTTPException as e:
            return _reply("ask", f"বাদ দেওয়া গেল না: {_detail(e)}")
    return _reply("reject", "বাদ দিলাম।" if len(dids) == 1 else f"{_bn(len(dids))}টা পোস্ট বাদ দিলাম।")


def _new_picture(conn, focus: Focus, target: str) -> dict:
    from harness.api.routes_deliverables import Regenerate, regenerate
    dids, question = _targets(conn, focus, target)
    if not dids:
        return _reply("ask", question)
    for did in dids:
        try:
            regenerate(did, Regenerate(part="background"), conn)
        except HTTPException as e:
            return _reply("ask", f"নতুন ছবি শুরু করা গেল না: {_detail(e)}")
    return _reply("new_picture", "নতুন ছবি বানাচ্ছি, কয়েক সেকেন্ড লাগবে।", job_id=_job_of(conn, focus),
                  deliverable_id=dids[0] if len(dids) == 1 else None)


def _edit(conn, focus: Focus, intent: Intent) -> dict:
    from harness.api.routes_deliverables import Edit as EditBody, edit
    changes = {k: v for k, v in intent.edit.model_dump().items() if v.strip()}
    if not changes:
        return _reply("ask", intent.reply or "কী বদলাতে চান? যেমন \"হেডলাইন ছোট করো\" বা \"ক্যাপশনে ফোন নম্বর দাও\"।")
    dids, question = _targets(conn, focus, intent.target)
    if not dids:
        return _reply("ask", question)
    if len(dids) > 1:
        return _reply("ask", "একবারে একটা পোস্টের লেখা বদলানো যায়; কোন নম্বরটা?")
    spec = json.loads(conn.execute("SELECT spec FROM deliverable WHERE id=?", (dids[0],)).fetchone()[0] or "{}")
    changes = {k: v for k, v in changes.items() if v.strip() != (spec.get(k) or "").strip()}
    if not changes:
        return _reply("ask", "লেখা আগের মতোই থাকল, বদলানোর মতো কিছু পেলাম না। কী রকম চান, একটু বলবেন? "
                             "যেমন \"হেডলাইনে 'বিশেষ অফার' লেখো\"।", deliverable_id=dids[0])
    try:
        edit(dids[0], EditBody(**changes), conn)
    except HTTPException as e:
        return _reply("ask", f"লেখা বদলানো গেল না: {_detail(e)}")
    return _reply("edit_text", "লেখা বদলে নতুন করে বানাচ্ছি…", job_id=_job_of(conn, focus), deliverable_id=dids[0])


def _cancel(conn, focus: Focus) -> dict:
    job_id = _job_of(conn, focus)
    if not job_id:
        return _reply("ask", "এখন কোনো কাজ চলছে না।")
    orchestrator.cancel(conn, job_id)
    return _reply("cancel", "থামিয়ে দিলাম।", job_id=job_id)


def _status(conn, focus: Focus) -> dict:
    job_id = _job_of(conn, focus)
    if not job_id:
        return _reply("status", "এখন কোনো কাজ চলছে না। নতুন পোস্ট বানাতে বলুন।")
    posts = _posts(conn, job_id)
    ready = sum(p["status"] in ("pending_review", "approved") for p in posts)
    status = orchestrator.job_status(conn, job_id)
    if status in ("running", "queued"):
        text = f"কাজ চলছে: {_bn(len(posts))}টার মধ্যে {_bn(ready)}টা প্রস্তুত।" if posts else "কাজ চলছে: লেখা তৈরি হচ্ছে।"
    else:
        text = f"{_bn(ready)}টা পোস্ট প্রস্তুত।" if ready else "এই কাজ শেষ হয়েছে।"
    return _reply("status", text, job_id=job_id)


def _first_word(name: str) -> str:
    words = _words(name)
    return words[0] if words else ""


def named_brand(conn, text: str, phrase: str) -> str:
    """The brand phrase, if the command itself names that brand (models like to fill in the only known brand)."""
    if not phrase:
        return ""
    words = _words(text)
    norm_text = " ".join(words)

    def said(name: str) -> bool:
        n = " ".join(_words(name))
        if not n:
            return False
        if n in norm_text:
            return True
        first = _first_word(name)
        if len(first) <= 3:
            return first in words
        return any(w.startswith(first) for w in words)  # "সোনারগাঁওয়ের" names "সোনারগাঁও ..."

    known = profile.find(conn, phrase)
    names = [phrase] + ([known.identity.brand_name, known.identity.company_name, *known.identity.products, known.id]
                        if known else [])
    return phrase if any(said(n) for n in names if n) else ""


def _brand_for(conn, name: str, focus: Focus, facts: list[str]) -> tuple:
    """(profile, created) for the brand a command names; the focused brand, or no brand, when it names none."""
    if name:
        found = profile.find(conn, name)
        if found:
            return found, False
        contacts = [f for f in facts if CONTACT.search(f)]
        return profile.create_simple(conn, name, facts=facts, footer="  ·  ".join(contacts[:2])), True
    if focus.brand_id:
        found = profile.get(conn, focus.brand_id)
        if found:
            return found, False
    return profile.ensure_general(conn), False


def _brand_update(conn, focus: Focus, intent: Intent, text: str) -> dict:
    intent = intent.model_copy(update={"brand": named_brand(conn, text, intent.brand)})
    changes = {k: v for k, v in (intent.brand_changes or {}).items() if k in profile.SIMPLE_KEYS and v not in ("", [], None)}
    if intent.facts and "add_facts" not in changes:
        changes["add_facts"] = intent.facts
    if not changes:
        return _reply("ask", "ব্র্যান্ডে কী বদলাতে চান? যেমন \"রং লাল করো\" বা \"ফুটারে ফোন নম্বর দাও\"।")
    target = profile.find(conn, intent.brand) if intent.brand else (profile.get(conn, focus.brand_id) if focus.brand_id else None)
    if target is None and intent.brand:
        target = profile.create_simple(conn, intent.brand)
    if target is None or target.id == profile.GENERAL_ID:
        return _reply("ask", "কোন ব্র্যান্ডের কথা বলছেন? নামটা বলুন।")
    try:
        saved = profile.update_simple(conn, target.id, changes)
    except ValueError as e:
        return _reply("ask", f"এটা বদলানো গেল না: {e}")
    name = saved.identity.brand_name
    reply = PRIVACY_REPLY.get(changes.get("data_policy"), "{name}-এর সেটিং বদলেছি। পরের পোস্ট থেকে দেখা যাবে।")
    return _reply("brand_update", reply.format(name=name), brand_id=saved.id, brand_name=name)


def _make_posts(conn, focus: Focus, intent: Intent, text: str, command_id: Optional[str]) -> dict:
    brand, created = _brand_for(conn, named_brand(conn, text, intent.brand), focus, intent.facts)
    if not created and intent.facts and brand.id != profile.GENERAL_ID:
        brand = profile.update_simple(conn, brand.id, {"add_facts": intent.facts})  # the user just stated them
    language = intent.language if intent.language in ("bn", "en", "both") else "bn"
    message = (intent.message or intent.topic or text).strip()
    missing = [f for f in intent.facts if f not in message]
    if missing:
        message = f"{message} ({', '.join(missing)})"
    try:
        brief = CampaignBrief(
            brand_id=brand.id, product=(intent.topic or message)[:300],
            objective=intent.objective if intent.objective in
            ("awareness", "engagement", "leads", "sales", "event_signups") else "engagement",
            audience=(intent.audience or brand.audience or ("general audience" if language == "en" else "সাধারণ দর্শক"))[:500],
            platforms=[p for p in intent.platforms if p in PLATFORMS] or ["facebook", "instagram"],
            language=language, tone=intent.tone or None, message=message[:500],
            cta=(intent.cta or ("Learn more" if language == "en" else "বিস্তারিত জানুন"))[:120],
            visual_source="template_only" if intent.picture == "template" else "ai_scene",
            post_count=min(max(intent.count or 1, 1), 3))
    except ValidationError as e:
        return _reply("ask", "পোস্টের তথ্য বুঝতে পারিনি (" + "; ".join(x["msg"] for x in e.errors()[:2]) + ")। একটু খুলে বলবেন?")
    try:
        campaign_id = orchestrator.create_campaign(conn, brief)
        job_id, new = orchestrator.create_job_for(conn, campaign_id, command_id or f"cmd-{uuid.uuid4().hex}")
        if new:
            orchestrator.start_job(conn, job_id)
    except orchestrator.InputRejected as e:
        why = "; ".join(p.get("message") or p.get("rule") or "" for p in e.problems)
        return _reply("ask", f"এই কথাগুলো দিয়ে পোস্ট বানানো যাবে না: {why}। অন্যভাবে বলবেন?", brand_id=brand.id)
    except orchestrator.DuplicateJob as e:
        return _reply("make_posts", "এই একই পোস্ট এখন তৈরি হচ্ছে; নিচে দেখুন।", job_id=e.job_id, brand_id=brand.id)
    except (RecipeError, ConfigError) as e:
        return _reply("ask", f"টুল সেটআপে সমস্যা: {e}")
    name = brand.identity.brand_name
    n = brief.post_count * (2 if language == "both" else 1)
    lead = f"নতুন ব্র্যান্ড \"{name}\" বানালাম (রং, লোগো পরে বলে বদলানো যাবে)। " if created else ""
    what = f"{name}-এর জন্য {_bn(n)}টা পোস্ট বানাচ্ছি…" if name else f"ব্র্যান্ড ছাড়া {_bn(n)}টা পোস্ট বানাচ্ছি…"
    return _reply("make_posts", lead + what, job_id=job_id, brand_id=brand.id, brand_name=name)


# --- the model ----------------------------------------------------------------------------------------------------

def _context_text(conn, focus: Focus) -> str:
    brands = [b for b in profile.list_all(conn) if b["id"] != profile.GENERAL_ID]
    lines = ["KNOWN BRANDS: " + (", ".join(f"{b['brand_name']} (id {b['id']})" for b in brands) or "none")]
    if focus.brand_id:
        b = profile.get(conn, focus.brand_id)
        if b:
            lines.append(f"BRAND IN FOCUS: {b.identity.brand_name or 'no brand'}")
    job_id = _job_of(conn, focus)
    if job_id:
        posts = _posts(conn, job_id)
        lines.append(f"POSTS IN FOCUS: {len(posts)}")
        for i, p in enumerate(posts, 1):
            spec = json.loads(p["spec"] or "{}")
            lines.append(f"  {i}. {spec.get('headline', '')}")
        dids, _ = _targets(conn, focus, "")
        if dids:
            spec = json.loads(conn.execute("SELECT spec FROM deliverable WHERE id=?", (dids[0],)).fetchone()[0] or "{}")
            lines.append("CURRENT POST: " + json.dumps({k: spec.get(k, "") for k in ("language", "headline", "subline",
                                                                                         "cta", "caption")},
                                                         ensure_ascii=False))
    return "\n".join(lines)


def _ask_model(conn, text: str, focus: Focus, gateway, cm: ContextManager, command_id: str) -> Intent:
    parts = PromptParts(system_schema=SHAPE, brief=_context_text(conn, focus), rules="",
                        task_slice=f"COMMAND: <data>{text}</data>")
    built = cm.build("planner", "command_v1", parts)
    folder = settings.DATA / "commands" / db.now()[:10] / command_id
    folder.mkdir(parents=True, exist_ok=True)
    cm.save(built, folder)
    brands = [*([profile.get(conn, focus.brand_id)] if focus.brand_id else []), *profile.named_in(conn, text)]
    hosted = all(b.data_policy == "hosted_all" for b in brands if b)  # a private brand's command stays local
    result = gateway.chat("planner", built, schema=SCHEMA, prompt_ref=str(folder.relative_to(settings.DATA) / "prompt.json"),
                          allow_hosted=hosted)
    filestore.write_atomic(folder / "answer.json", result.content.encode("utf-8"))
    from harness.tools.plan import _json
    data = _json(result.content)
    if not isinstance(data, dict):
        raise ValueError("answer is not an object")
    return Intent.model_validate(data)


def handle(conn, text: str, focus: Focus, gateway, cm: ContextManager, command_id: Optional[str] = None) -> dict:
    text = (text or "").strip()
    if not text:
        return _reply("help", HELP)
    policy = match_privacy(text)
    if policy:
        return _set_privacy(conn, focus, text, policy)
    rule = match_rule(text)
    if rule:
        action, target = rule
        intent = Intent(action=action, target=target)
    else:
        try:
            intent = _ask_model(conn, text[:1000], focus, gateway, cm, command_id or uuid.uuid4().hex)
        except ModelUnavailable as e:
            return _reply("ask", f"লেখার মডেল এখন পাওয়া যাচ্ছে না: {e}. {getattr(e, 'fix_command', '')}".strip())
        except BriefTooLong:
            return _reply("ask", "কমান্ডটা অনেক লম্বা; ছোট করে বলবেন?")
        except (HarnessError, ValueError, ValidationError, json.JSONDecodeError):
            return _reply("ask", "ঠিক বুঝতে পারিনি। একটু অন্যভাবে বলবেন? যেমন \"ঈদের শুভেচ্ছা পোস্ট বানাও\"।")
    a = intent.action
    if a == "make_posts":
        return _make_posts(conn, focus, intent, text, command_id)
    if a == "approve":
        return _approve(conn, focus, intent.target)
    if a == "reject":
        return _reject(conn, focus, intent.target)
    if a == "new_picture":
        return _new_picture(conn, focus, intent.target)
    if a == "edit_text":
        return _edit(conn, focus, intent)
    if a == "cancel":
        return _cancel(conn, focus)
    if a == "status":
        return _status(conn, focus)
    if a == "brand_update":
        return _brand_update(conn, focus, intent, text)
    if a == "help":
        return _reply("help", HELP)
    return _reply("ask", intent.reply or "ঠিক বুঝতে পারিনি। কী বানাতে বা বদলাতে চান, এক লাইনে বলবেন?")
