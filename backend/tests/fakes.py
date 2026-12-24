"""Test doubles for the Model Gateway and image adapters."""
import json

from harness.core.gateway import GatewayResult
from harness.errors import ModelUnavailable


class FakeGateway:
    def __init__(self, answers=None, unavailable=False):
        self.answers = list(answers or [])
        self.calls = []
        self.unavailable = unavailable

    def chat(self, role, built, schema, task_id=None, prompt_ref=None, allow_hosted=False):
        if self.unavailable:
            raise ModelUnavailable("Model qwen3:4b is not installed", "ollama pull qwen3:4b")
        self.calls.append({"role": role, "built": built, "schema": schema, "allow_hosted": allow_hosted})
        answer = self.answers.pop(0) if self.answers else {}
        content = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
        return GatewayResult(content=content, model="qwen3:4b", digest="abc", tokens_in=100,
                             tokens_out=50, prompt_ms=10, gen_ms=10)

    def health(self, role):
        from harness.core.gateway import Health
        return Health(not self.unavailable, "" if not self.unavailable else "missing", "ollama pull qwen3:4b")


CONCEPTS = {"concepts": [
    {"title": "Open doors", "hook": "নতুন অধ্যায় শুরু হোক এখানে", "idea": "Students arriving on campus"},
    {"title": "Dream big", "hook": "স্বপ্ন গড়ো আমাদের সাথে", "idea": "A student looking at the city"},
    {"title": "Together", "hook": "একসাথে এগিয়ে যাই", "idea": "Friends studying"}], "chosen": 1}


def copy(**kw):
    base = {"headline": "স্বপ্ন গড়ো আমাদের সাথে", "subline": "স্প্রিং ২০২৭ সেশনে ভর্তি চলছে",
            "cta": "আজই আবেদন করো", "caption": "তোমার নতুন অধ্যায় শুরু হোক এখানে। হটলাইন 16701",
            "hashtags": ["#Admission", "#Dhaka"],
            "image_prompt": "young students walking on a sunny modern campus, photographic, no text, no letters, no logos",
            "negative_prompt": "text, watermark"}
    base.update(kw)
    return base
