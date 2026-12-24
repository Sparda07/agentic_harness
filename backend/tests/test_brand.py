from pathlib import Path

import pytest
from pydantic import ValidationError

from harness.brand import context_builder, profile
from harness.models import CampaignBrief
from scripts import seed_su_brand

SKILL = seed_su_brand.DEFAULT_SKILL_DIR


def su_brief(**kw):
    base = dict(brand_id="su", product="Undergraduate admission, Spring 2027", objective="leads",
                audience="HSC graduates", platforms=["facebook"], language="bn",
                message="ভর্তি চলছে", cta="আজই আবেদন করো")
    base.update(kw)
    return CampaignBrief(**base)


@pytest.fixture
def seeded(conn):
    if not SKILL.exists():
        pytest.skip("Sonargaon University skill assets not found on this machine")
    seed_su_brand.seed(conn, skill_dir=SKILL, download_fonts=False)
    return profile.get(conn, "su")


def test_image_pack_has_no_brand_name_or_facts(seeded):
    snap = context_builder.build_packs(seeded, su_brief(), [])
    text = str(snap["image_style_pack"]).lower()
    assert "sonargaon" not in text and "16701" not in text and "su.edu.bd" not in text
    assert snap["image_style_pack"]["style_words"]


def test_render_pack_paths_exist_after_seed(seeded):
    snap = context_builder.build_packs(seeded, su_brief(), [])
    rp = snap["render_pack"]
    assert Path(rp["logo_light"]).exists() and Path(rp["logo_dark"]).exists()
    assert rp["colors"]["primary"] == "#2B3175" and rp["colors"]["secondary"] == "#CC1579"


def test_qc_rules_carry_banned_words_and_facts(seeded):
    snap = context_builder.build_packs(seeded, su_brief(), [])
    assert "ছাড়" in snap["qc_rules"]["banned_words"]
    assert any("16701" in f for f in snap["qc_rules"]["facts"])
    assert snap["data_policy"] == "hosted_all"


def test_feedback_notes_enter_llm_pack(seeded):
    notes = [{"kind": "rule", "text": "avoid the word 'সেরা'", "language": "bn", "platform": None}]
    snap = context_builder.build_packs(seeded, su_brief(), notes)
    assert snap["llm_pack"]["feedback"] == ["avoid the word 'সেরা'"]


def test_profile_version_increments(seeded, conn):
    before = seeded.profile_version
    seeded.identity.description = "Updated description"
    profile.save(conn, seeded)
    again = profile.get(conn, "su")
    assert again.profile_version == before + 1
    assert again.identity.description == "Updated description"


def test_brief_rejects_unknown_platform():
    with pytest.raises(ValidationError):
        su_brief(platforms=["myspace"])


# --- general brands: no brand, or a brand made from a name ------------------------------------------------------

def test_built_in_unbranded_profile_is_created_once(conn):
    first = profile.ensure_general(conn)
    again = profile.ensure_general(conn)
    assert first.id == "general" and again.profile_version == first.profile_version == 1
    assert first.identity.brand_name == "" and first.visual.show_wordmark is False
    assert first.data_policy == "hosted_all"


def test_unbranded_pack_names_no_brand(conn):
    p = profile.ensure_general(conn)
    brief = CampaignBrief(brand_id="general", product="ঈদ", objective="engagement", audience="সবাই",
                          platforms=["facebook"], language="bn", message="ঈদ মোবারক", cta="শুভেচ্ছা জানাও")
    packs = context_builder.build_packs(p, brief, [])
    assert packs["qc_rules"]["brand_names"] == []
    assert packs["render_pack"]["wordmark"] == "" and packs["render_pack"]["logo_light"] == ""
    assert "no brand" in packs["llm_pack"]["description"].lower()


def test_brand_from_a_name_gets_defaults_and_is_found_again(conn):
    b = profile.create_simple(conn, "রহিম বেকারি", facts=["01712-345678"], footer="ফোন 01712-345678")
    assert b.identity.brand_name == "রহিম বেকারি" and b.identity.facts == ["01712-345678"]
    assert b.visual.colors.primary.startswith("#") and b.visual.logo_light == "" and b.visual.show_wordmark
    assert b.data_policy == "hosted_all" and b.visual.footer == "ফোন 01712-345678"
    assert profile.find(conn, "রহিম বেকারি").id == b.id
    assert profile.create_simple(conn, "রহিম বেকারি").id == b.id  # no duplicate


def test_find_matches_names_and_products_loosely(seeded, conn):
    assert profile.find(conn, "sonargaon").id == "su"
    assert profile.find(conn, "সোনারগাঁও ইউনিভার্সিটির").id == "su"
    assert profile.find(conn, "SU").id == "su"
    assert profile.find(conn, "অচেনা দোকান") is None


def test_simple_update_changes_colours_facts_and_footer(conn):
    b = profile.create_simple(conn, "Green Leaf Cafe")
    after = profile.update_simple(conn, b.id, {"primary": "#0A7D3B", "accent": "#FFD23F", "add_facts": ["greenleaf.com.bd"],
                                               "footer": "greenleaf.com.bd", "tone": "friendly, warm"})
    assert after.profile_version == b.profile_version + 1
    assert after.visual.colors.primary == "#0A7D3B" and after.visual.colors.accent == "#FFD23F"
    assert after.identity.facts == ["greenleaf.com.bd"] and after.visual.footer == "greenleaf.com.bd"
    assert after.voice.tone_words == ["friendly", "warm"]
    with pytest.raises(ValueError):
        profile.update_simple(conn, b.id, {"primary": "green-ish"})


def test_new_brand_without_logo_shows_its_name_and_borrows_fonts(conn, isolated):
    shared = isolated / "brands" / "su" / "fonts"
    shared.mkdir(parents=True)
    for f in ("Poppins-Regular.ttf", "HindSiliguri-Regular.ttf"):
        (shared / f).write_bytes(b"font")
    b = profile.create_simple(conn, "Green Leaf Cafe")
    brief = CampaignBrief(brand_id=b.id, product="Coffee", objective="sales", audience="office workers",
                          platforms=["instagram"], language="en", message="New cold brew", cta="Try it today")
    rp = context_builder.build_packs(b, brief, [])["render_pack"]
    assert rp["wordmark"] == "Green Leaf Cafe"
    assert rp["fonts"]["files"]["Poppins"] and rp["fonts"]["files"]["Hind Siliguri"]
