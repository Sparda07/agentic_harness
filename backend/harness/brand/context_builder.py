"""Brand Context Builder: four packs per job, frozen into the job's brand snapshot.

The engines never see the whole profile:
- LLM pack: voice, audience, rules, facts, a few examples, feedback notes
- Image style pack: style words only (may go to a hosted provider: no names, no facts)
- Render pack: logo and font files, colours, template (never passes through a model)
- QC rules: banned words, claims, facts, brand names, palette
"""
from __future__ import annotations

from pathlib import Path

from harness import filestore, settings
from harness.models import BrandProfile, CampaignBrief

FONT_FILES = {
    "Poppins": ["Poppins-Regular.ttf", "Poppins-SemiBold.ttf", "Poppins-Bold.ttf"],
    "Hind Siliguri": ["HindSiliguri-Regular.ttf", "HindSiliguri-SemiBold.ttf", "HindSiliguri-Bold.ttf"],
}


def _abs(path: str) -> str:
    if not path:
        return ""
    p = Path(path)
    return str(p if p.is_absolute() else (settings.DATA / p).resolve())


def _font_paths(brand_id: str, families: list[str]) -> dict[str, list[str]]:
    """Font files for each family: the brand's own folder first, then any other brand's (all are open-licence fonts)."""
    folders = [filestore.brand_dir(brand_id) / "fonts", settings.DATA / "fonts",
               *sorted((settings.DATA / "brands").glob("*/fonts"))]
    out: dict[str, list[str]] = {}
    for fam in dict.fromkeys(families):
        files = []
        for f in FONT_FILES.get(fam, []):
            hit = next((folder / f for folder in folders if (folder / f).exists()), None)
            if hit:
                files.append(str(hit.resolve()))
        out[fam] = files
    return out


def _examples(profile: BrandProfile, brief: CampaignBrief, limit: int = 3) -> list[dict]:
    langs = set(brief.languages())
    picked = [e for e in profile.examples
              if e.get("language") in langs and (not e.get("platform") or e.get("platform") in brief.platforms)]
    return picked[-limit:]


def build_packs(profile: BrandProfile, brief: CampaignBrief, feedback_notes: list[dict]) -> dict:
    v, g, vis = profile.voice, profile.guidelines, profile.visual
    langs = set(brief.languages())
    feedback = [n["text"] for n in feedback_notes
                if n.get("language") in (None, *langs) and (not n.get("platform") or n["platform"] in brief.platforms)][:3]
    brand_names = [n for n in dict.fromkeys([profile.identity.brand_name, profile.identity.company_name,
                                             *profile.identity.products]) if n and n.strip()]
    has_logo = bool(vis.logo_light or vis.logo_dark)
    return {
        "brand_id": profile.id,
        "brand_name": profile.identity.brand_name,
        "company_name": profile.identity.company_name,
        "profile_version": profile.profile_version,
        "data_policy": profile.data_policy,
        "llm_pack": {
            "brand": profile.identity.brand_name,
            "description": profile.identity.description,
            "audience": brief.audience or profile.audience,
            "tone": brief.tone or ", ".join(v.tone_words),
            "voice_detail": v.style,
            "voice_line": f"Tone: {brief.tone or ', '.join(v.tone_words)}.",
            "avoid_words": v.avoid_words,
            "emoji_policy": v.emoji_policy,
            "do": g.do,
            "dont": g.dont,
            "required_lines": g.required_lines,
            "facts": profile.identity.facts,
            "examples": _examples(profile, brief),
            "feedback": feedback,
        },
        "image_style_pack": {
            "style_words": profile.visual_style.style_words,
            "negative_words": profile.visual_style.negative_words,
        },
        "render_pack": {
            "logo_light": _abs(vis.logo_light),
            "logo_dark": _abs(vis.logo_dark),
            "colors": vis.colors.model_dump(),
            "gradient": vis.gradient or [vis.colors.primary, vis.colors.secondary],
            "fonts": {**vis.fonts.model_dump(),
                      "files": _font_paths(profile.id, [vis.fonts.display, vis.fonts.body, vis.fonts.bangla])},
            "template_id": vis.template_id,
            "footer": vis.footer,
            "wordmark": "" if has_logo or not vis.show_wordmark else profile.identity.brand_name,
        },
        "qc_rules": {
            "banned_words": list(dict.fromkeys([*g.banned_words, *v.avoid_words])),
            "allowed_claims": g.allowed_claims,
            "facts": profile.identity.facts,
            "brand_names": brand_names,
            "required_lines": g.required_lines,
            "palette": [c for c in [vis.colors.primary, vis.colors.secondary, vis.colors.accent, *vis.gradient] if c],
        },
    }
