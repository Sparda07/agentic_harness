"""Pydantic models shared by the API, the agent core and the tools."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Platform = Literal["facebook", "instagram", "linkedin"]
Language = Literal["bn", "en"]


class CampaignBrief(BaseModel):
    brand_id: str = Field(min_length=1)
    product: str = Field(min_length=2, max_length=300, description="Product or service")
    objective: Literal["awareness", "engagement", "leads", "sales", "event_signups"]
    audience: str = Field(min_length=2, max_length=500)
    platforms: list[Platform] = Field(min_length=1)
    language: Literal["bn", "en", "both"]
    tone: str | None = Field(default=None, max_length=300)
    message: str = Field(min_length=2, max_length=500, description="The one thing to remember")
    cta: str = Field(min_length=2, max_length=120, description="Call to action")
    locked_text: list[str] = Field(default_factory=list, description="Exact wording, used unchanged")
    visual_source: Literal["ai_scene", "template_only"] = "ai_scene"
    post_count: int = Field(default=1, ge=1, le=3)
    carousel: int = Field(default=0, ge=0, le=5, description="Slides in one carousel post (2-5); 0 = single posts")
    story: bool = Field(default=False, description="Also export each post as a 1080x1920 Story")
    template_id: str = Field(default="", max_length=40, description="Design; empty means the brand's default")

    @field_validator("carousel")
    @classmethod
    def no_one_slide_carousel(cls, v: int) -> int:
        return 0 if v == 1 else v

    @field_validator("platforms")
    @classmethod
    def unique_platforms(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))

    @field_validator("locked_text")
    @classmethod
    def strip_locked(cls, v: list[str]) -> list[str]:
        return [s.strip() for s in v if s and s.strip()]

    def languages(self) -> list[str]:
        return ["bn", "en"] if self.language == "both" else [self.language]


class Concept(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    hook: str = Field(min_length=2, max_length=200)
    idea: str = Field(min_length=2, max_length=300)


class ConceptSet(BaseModel):
    concepts: list[Concept] = Field(min_length=1, max_length=3)
    chosen: int = Field(ge=0, le=2)


class ImageDeliverableSpec(BaseModel):
    id: str
    platform: Platform
    platforms: list[Platform] = Field(default_factory=list, description="Every platform this post is exported for")
    size: str = Field(pattern=r"^\d{3,4}x\d{3,4}$")
    language: Language
    headline: str = Field(min_length=1, max_length=200)
    subline: str = Field(default="", max_length=300)
    cta: str = Field(min_length=1, max_length=120)
    visual_source: Literal["ai_scene", "template_only"] = "ai_scene"
    image_prompt: str = Field(default="", max_length=1500)
    negative_prompt: str = Field(default="", max_length=600)
    caption: str = Field(default="", max_length=3000)
    hashtags: list[str] = Field(default_factory=list)
    template_id: str = Field(default="", max_length=40, description="Design; empty means the brand's default")
    story: bool = Field(default=False, description="Also export a 1080x1920 Story")
    variant_of: str = Field(default="", max_length=80, description="Deliverable this one is an alternative to")
    slide: int = Field(default=0, ge=0, le=5, description="Carousel slide number, 1-based; 0 = not a carousel")
    slides: int = Field(default=0, ge=0, le=5)

    def all_platforms(self) -> list[str]:
        return self.platforms or [self.platform]

    def copy_fields(self) -> dict[str, str]:
        return {"headline": self.headline, "subline": self.subline, "cta": self.cta, "caption": self.caption}

    def width_height(self) -> tuple[int, int]:
        w, h = self.size.split("x")
        return int(w), int(h)


class ContentPlan(BaseModel):
    concept: Concept
    deliverables: list[ImageDeliverableSpec] = Field(min_length=1)


# --- brand profile -------------------------------------------------------------

class BrandIdentity(BaseModel):
    company_name: str
    brand_name: str
    description: str = ""
    products: list[str] = Field(default_factory=list)
    facts: list[str] = Field(default_factory=list, description="Confirmed facts copy may repeat")


class BrandColors(BaseModel):
    primary: str
    secondary: str
    accent: str = "#F8BD23"
    text_on_dark: str = "#FFFFFF"
    text_on_light: str = "#1E2A78"


class BrandFonts(BaseModel):
    display: str = "Poppins"
    body: str = "Poppins"
    bangla: str = "Hind Siliguri"


class BrandVisual(BaseModel):
    logo_light: str = Field(default="", description="Logo for light backgrounds, path inside data/")
    logo_dark: str = Field(default="", description="Logo for dark backgrounds, path inside data/")
    colors: BrandColors
    gradient: list[str] = Field(default_factory=list)
    fonts: BrandFonts = Field(default_factory=BrandFonts)
    template_id: str = "post_classic"
    footer: str = Field(default="", description="Small brand line at the bottom, from confirmed facts")
    show_wordmark: bool = Field(default=True, description="Without a logo, show the brand name in the logo chip")


class BrandVoice(BaseModel):
    tone_words: list[str] = Field(default_factory=list)
    style: str = ""
    avoid_words: list[str] = Field(default_factory=list)
    emoji_policy: str = "few"


class BrandGuidelines(BaseModel):
    do: list[str] = Field(default_factory=list)
    dont: list[str] = Field(default_factory=list)
    banned_words: list[str] = Field(default_factory=list)
    allowed_claims: list[str] = Field(default_factory=list)
    required_lines: list[str] = Field(default_factory=list)


class BrandVisualStyle(BaseModel):
    style_words: str = ""
    negative_words: str = ""


class BrandProfile(BaseModel):
    id: str
    profile_version: int = 1
    identity: BrandIdentity
    visual: BrandVisual
    voice: BrandVoice = Field(default_factory=BrandVoice)
    audience: str = ""
    guidelines: BrandGuidelines = Field(default_factory=BrandGuidelines)
    visual_style: BrandVisualStyle = Field(default_factory=BrandVisualStyle)
    data_policy: Literal["local_only", "hosted_images", "hosted_all"] = "hosted_images"
    examples: list[dict] = Field(default_factory=list)
