"""The command box: voice to text (POST /voice) and plain-language commands (POST /command)."""
from __future__ import annotations

import io
import time
import wave
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from harness import db, secrets, settings
from harness.api.deps import get_conn
from harness.errors import HarnessError, ProviderConfigError, QuotaError
from harness.providers.cloudflare import CloudflareSpeech

router = APIRouter(tags=["command"])

MAX_AUDIO_S = 60
MAX_AUDIO_BYTES = 4 * 2**20


def make_speech() -> CloudflareSpeech:
    return CloudflareSpeech()


def _seconds(audio: bytes) -> float:
    try:
        with wave.open(io.BytesIO(audio)) as w:
            return round(w.getnframes() / float(w.getframerate()), 2)
    except (wave.Error, EOFError, ZeroDivisionError) as exc:
        raise HTTPException(422, {"message": "শুধু WAV অডিও নেওয়া যায়", "detail": str(exc)}) from exc


@router.post("/voice")
async def voice(request: Request, conn=Depends(get_conn)):
    """Bangla speech (WAV, up to 60 s) to text with Whisper on Cloudflare. The audio is not stored."""
    audio = await request.body()
    if len(audio) > MAX_AUDIO_BYTES:
        raise HTTPException(413, {"message": f"রেকর্ডিং {MAX_AUDIO_S} সেকেন্ডের বেশি হতে পারবে না"})
    seconds = _seconds(audio)
    if seconds > MAX_AUDIO_S:
        raise HTTPException(413, {"message": f"রেকর্ডিং {MAX_AUDIO_S} সেকেন্ডের বেশি হতে পারবে না"})
    speech = make_speech()
    if not speech.configured():
        raise HTTPException(503, {"message": "ভয়েসের জন্য Cloudflare সেটআপ লাগবে (python -m scripts.import_secrets)"})
    cfg = settings.load_yaml("models.yaml")["roles"]["speech"]
    started = time.monotonic()
    outcome, units, detail = "ok", 0.0, ""
    try:
        text, units = speech.transcribe(cfg, audio, seconds)
    except QuotaError as exc:
        outcome, detail = "quota", str(exc)
        raise HTTPException(429, {"message": "আজকের Cloudflare সীমা শেষ; লিখে কমান্ড দিন"}) from exc
    except ProviderConfigError as exc:
        outcome, detail = "error", str(exc)
        raise HTTPException(503, {"message": "Cloudflare টোকেন কাজ করছে না; টোকেন আবার সেট করুন"}) from exc
    except HarnessError as exc:
        outcome, detail = "error", str(exc)
        raise HTTPException(502, {"message": "কথা বোঝা গেল না, আবার চেষ্টা করুন বা লিখে দিন"}) from exc
    finally:
        conn.execute("INSERT INTO provider_call(id, provider, model_version, outcome, latency_ms, units_used, detail, at)"
                     " VALUES (?,?,?,?,?,?,?,?)",
                     (db.new_id("pc_"), cfg.get("provider", "cloudflare_speech"), cfg["model"], outcome,
                      int((time.monotonic() - started) * 1000), units, secrets.redact(detail)[:500], db.now()))
    return {"text": text, "seconds": seconds}


class CommandBody(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    command_id: Optional[str] = Field(default=None, max_length=80)
    job_id: Optional[str] = None
    deliverable_id: Optional[str] = None
    brand_id: Optional[str] = None

    @field_validator("text")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("লিখে বা বলে একটা কমান্ড দিন")
        return v


def make_gateway(conn):
    from harness.core.gateway import ModelGateway
    return ModelGateway(conn)


def make_context():
    from harness.core.context import ContextManager
    return ContextManager()


@router.post("/command")
def run_command(body: CommandBody, conn=Depends(get_conn)):
    """One plain-language command: make posts, change words or picture, save, brand settings..."""
    from harness import command
    focus = command.Focus(job_id=body.job_id, deliverable_id=body.deliverable_id, brand_id=body.brand_id)
    return command.handle(conn, body.text, focus, make_gateway(conn), make_context(), command_id=body.command_id)
