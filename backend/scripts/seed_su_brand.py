"""Create (or update) the Sonargaon University brand profile from the user's SU skill.

Usage: python scripts/seed_su_brand.py [--skill-dir PATH] [--no-fonts]

Facts and rules come from the skill's brand-and-content guide. Fonts (SIL Open
Font License) are downloaded once from the google/fonts repository.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from harness import db, filestore, settings  # noqa: E402
from harness.brand import profile as profiles  # noqa: E402
from harness.brand.context_builder import FONT_FILES  # noqa: E402
from harness.models import (BrandColors, BrandFonts, BrandGuidelines, BrandIdentity, BrandProfile,  # noqa: E402
                            BrandVisual, BrandVisualStyle, BrandVoice)

DEFAULT_SKILL_DIR = Path.home() / (
    ".claude/plugins/synced/6db47806-1a5e-4515-bc32-8151cb189977_d78898c7-bca6-445b-b421-55b7d17a6567/"
    "sonargaon-university/skills/sonargaon-university")
FONT_URLS = {
    "Poppins-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/Poppins-Regular.ttf",
    "Poppins-SemiBold.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/Poppins-SemiBold.ttf",
    "Poppins-Bold.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/poppins/Poppins-Bold.ttf",
    "HindSiliguri-Regular.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/hindsiliguri/HindSiliguri-Regular.ttf",
    "HindSiliguri-SemiBold.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/hindsiliguri/HindSiliguri-SemiBold.ttf",
    "HindSiliguri-Bold.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/hindsiliguri/HindSiliguri-Bold.ttf",
}


def su_profile() -> BrandProfile:
    return BrandProfile(
        id="su",
        identity=BrandIdentity(
            company_name="Sonargaon University",
            brand_name="Sonargaon University (SU)",
            description=("UGC-approved private university in Dhaka, established in 2012, run by the Sonargaon "
                         "University Trust. Three faculties: Science & Engineering, Business, Arts & Humanities."),
            products=["সোনারগাঁও বিশ্ববিদ্যালয়", "সোনারগাঁও ইউনিভার্সিটি", "SU"],
            facts=[
                "Hotline 16701", "01933-669966", "su.edu.bd", "admission@su.edu.bd", "Estd. 2012",
                "UGC ID 97", "UGC & Govt. Approved", "21,000+ alumni", "6,000+ students", "350+ faculty members",
                "13 undergraduate programs", "9 Master's programs", "15+ labs", "20+ buses", "28 clubs",
                "3 campuses in Dhaka", "We will rise up, We will shine",
                "Quality Education, National Needs, Global Standards",
            ],
        ),
        visual=BrandVisual(
            logo_light="brands/su/logo/su-horizontal-lockup-color.png",
            logo_dark="brands/su/logo/su-horizontal-lockup-white.png",
            colors=BrandColors(primary="#2B3175", secondary="#CC1579", accent="#F8BD23",
                               text_on_dark="#FFFFFF", text_on_light="#1E2A78"),
            gradient=["#323075", "#CC1579"],
            fonts=BrandFonts(display="Poppins", body="Poppins", bangla="Hind Siliguri"),
            template_id="post_classic",
            footer="Hotline 16701  ·  su.edu.bd",
        ),
        voice=BrandVoice(
            tone_words=["inspirational", "motivational", "warm", "aspirational"],
            style=("Uplifting and aspirational, never transactional. Mixed Bangla-English: lead with Bangla warmth "
                   "and weave in English terms naturally. Make students feel they are joining something meaningful. "
                   "Short, clear sentences for HSC graduates and parents."),
            avoid_words=["ছাড়", "discount", "ডিসকাউন্ট", "ডিস্কাউন্ট"],
            emoji_policy="few, optional",
        ),
        audience="HSC and Diploma graduates and their parents in Bangladesh; prospective Master's students",
        guidelines=BrandGuidelines(
            do=["Frame financial support as স্কলারশিপ, টিউশন ফি ওয়েভার, মেধাবৃত্তি or সুযোগ",
                "Keep every claim to the confirmed facts",
                "Point fee and eligibility questions to the hotline 16701 or su.edu.bd"],
            dont=["Quote a fixed total cost for a program", "State a UGC approval date",
                  "Invent faculty names, rankings, placement numbers or deadlines",
                  "Promote programs SU does not offer: Pharmacy, English, MSc, short courses"],
            banned_words=["100% job placement", "guaranteed admission", "job guarantee", "চাকরির নিশ্চয়তা",
                          "No. 1", "#1"],
            allowed_claims=[],
            required_lines=[],
        ),
        visual_style=BrandVisualStyle(
            style_words=("young Bangladeshi university students, modern campus in Dhaka, bright natural daylight, clean "
                         "composition, warm optimistic mood"),
            negative_words="text, letters, logo, watermark, cartoon, distorted faces, extra fingers, blurry",
        ),
        data_policy="hosted_all",  # brief text may go to the hosted planner (user approved, 24 Dec 2026)
    )


def fetch_fonts(folder: Path) -> list[str]:
    folder.mkdir(parents=True, exist_ok=True)
    missing = []
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        for name in [f for files in FONT_FILES.values() for f in files]:
            target = folder / name
            if target.exists():
                continue
            try:
                r = client.get(FONT_URLS[name])
                r.raise_for_status()
                filestore.write_atomic(target, r.content)
            except Exception:
                missing.append(name)
    return missing


def seed(conn, skill_dir: Path = DEFAULT_SKILL_DIR, download_fonts: bool = True) -> BrandProfile:
    logos = filestore.brand_dir("su") / "logo"
    logos.mkdir(parents=True, exist_ok=True)
    for name in ("su-horizontal-lockup-color.png", "su-horizontal-lockup-white.png"):
        src = Path(skill_dir) / "assets" / "logos" / name
        if not src.exists():
            raise FileNotFoundError(f"logo not found: {src}")
        shutil.copyfile(src, logos / name)
    if download_fonts:
        missing = fetch_fonts(filestore.brand_dir("su") / "fonts")
        if missing:
            print("fonts not downloaded (Nirmala UI will be used for Bangla):", ", ".join(missing))
    saved = profiles.save(conn, su_profile())
    for kind, name in (("logo", "su-horizontal-lockup-color.png"), ("logo", "su-horizontal-lockup-white.png")):
        conn.execute(
            "INSERT OR REPLACE INTO brand_asset(id, brand_id, kind, path, license_note) VALUES (?,?,?,?,?)",
            (f"su_{name}", "su", kind, f"brands/su/logo/{name}", "Sonargaon University brand asset"),
        )
    return saved


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skill-dir", type=Path, default=DEFAULT_SKILL_DIR)
    parser.add_argument("--no-fonts", action="store_true")
    args = parser.parse_args()
    conn = db.connect()
    db.migrate(conn)
    p = seed(conn, args.skill_dir, download_fonts=not args.no_fonts)
    print(f"brand 'su' saved, profile version {p.profile_version}, data folder {settings.DATA}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
