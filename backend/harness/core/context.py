"""Context Manager: builds each LLM prompt within its token budget and saves it.

Always kept: system prompt + schema, brand rules, brief, task slice.
Trimmed when over budget, in order: examples, feedback notes, then the brand
voice detail is cut to one line. Every call is stateless.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

from harness import filestore, settings

DEFAULT_LIMIT = 2500


class BriefTooLong(Exception):
    def __init__(self, counts: dict):
        super().__init__(f"brief too long: {counts}")
        self.counts = counts


@dataclass
class PromptParts:
    system_schema: str
    brief: str
    rules: str
    task_slice: str
    examples: str = ""
    feedback: str = ""
    voice_detail: str = ""
    voice_line: str = ""


@dataclass
class BuiltPrompt:
    messages: list[dict]
    tokens: int
    trimmed: list[str]
    template_version: str
    sha256: str
    counts: dict = field(default_factory=dict)


def default_tokenizer_path() -> Path:
    return settings.DATA / "models" / "qwen3-tokenizer.json"


class ContextManager:
    def __init__(self, limit: int = DEFAULT_LIMIT, tokenizer_path: Path | None | str = "default"):
        self.limit = limit
        path = default_tokenizer_path() if tokenizer_path == "default" else tokenizer_path
        self._tok = None
        if path and Path(path).exists():
            from tokenizers import Tokenizer
            tok = Tokenizer.from_file(str(path))
            # tokenizers 1.x encodes through a compiled tokenizer; 0.x encodes directly.
            self._tok = tok.compile() if hasattr(tok, "compile") else tok

    @property
    def exact(self) -> bool:
        return self._tok is not None

    def count(self, text: str) -> int:
        if not text:
            return 0
        if self._tok is not None:
            return len(self._tok.encode(text).ids)
        bangla = sum(1 for c in text if "\u0980" <= c <= "\u09ff")
        per_token = 0.9 if bangla / len(text) > 0.3 else 3.5  # measured: Qwen3 ≈ 1.1 tokens per Bangla character
        return math.ceil(len(text) / per_token)

    @staticmethod
    def template(name: str) -> str:
        return (settings.CONFIG / "prompts" / f"{name}.md").read_text(encoding="utf-8")

    @staticmethod
    def _compose(template: str, p: PromptParts, voice: str) -> list[dict]:
        system = "\n\n".join(s for s in [template.strip(), p.system_schema.strip(), p.rules.strip()] if s)
        user_parts = [p.brief, p.task_slice]
        if voice:
            user_parts.append(voice)
        if p.examples:
            user_parts.append(p.examples)
        if p.feedback:
            user_parts.append(p.feedback)
        user = "\n\n".join(s.strip() for s in user_parts if s and s.strip())
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def build(self, role: str, template_name: str, parts: PromptParts) -> BuiltPrompt:
        template = self.template(template_name)
        p = PromptParts(**asdict(parts))
        voice = p.voice_detail or p.voice_line
        counts = {k: self.count(v) for k, v in asdict(p).items()}
        counts["template"] = self.count(template)
        kept = counts["template"] + counts["system_schema"] + counts["rules"] + counts["brief"] + counts["task_slice"]
        trimmed: list[str] = []

        def total() -> int:
            return self.count("\n\n".join(m["content"] for m in self._compose(template, p, voice)))

        tokens = total()
        for name in ("examples", "feedback", "voice_detail"):
            if tokens <= self.limit:
                break
            if name == "voice_detail":
                if voice == p.voice_line:
                    continue
                voice = p.voice_line
            else:
                if not getattr(p, name):
                    continue
                setattr(p, name, "")
            trimmed.append(name)
            tokens = total()
        if tokens > self.limit:
            raise BriefTooLong({**counts, "kept": kept, "total": tokens, "limit": self.limit})
        messages = self._compose(template, p, voice)
        digest = hashlib.sha256(json.dumps(messages, ensure_ascii=False).encode("utf-8")).hexdigest()
        return BuiltPrompt(messages=messages, tokens=tokens, trimmed=trimmed, template_version=template_name,
                           sha256=digest, counts={**counts, "total": tokens, "limit": self.limit,
                                                  "exact": self.exact})

    def save(self, built: BuiltPrompt, task_dir: Path) -> Path:
        payload = json.dumps(asdict(built), ensure_ascii=False, indent=2).encode("utf-8")
        return filestore.write_atomic(Path(task_dir) / "prompt.json", payload)
