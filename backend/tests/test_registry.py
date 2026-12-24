import shutil

import pytest

from harness import settings
from harness.core import registry


def test_yaml_values_loaded(conn):
    reg = registry.load(conn)
    spec = reg.get("image.background")
    assert spec.timeout_s == {"hosted": 60, "local": 300}
    assert spec.retry["backoff_s"] == [30, 120, 600]
    assert spec.permission == "auto"
    assert spec.lane == "net"
    assert [a.name for a in spec.adapters] == [
        "cloudflare_flux_schnell", "hf_inference", "local_cpu_sd15_lcm", "template_background"]
    assert {a.name: a.enabled for a in spec.adapters}["local_cpu_sd15_lcm"] is False


def test_unknown_tool_in_recipe_rejected(conn):
    reg = registry.load(conn)
    with pytest.raises(registry.RecipeError, match="social.post"):
        reg.validate_recipe(["plan.concepts", "social.post"])


def test_disabled_tool_in_recipe_rejected(conn):
    reg = registry.load(conn)
    reg.set_enabled(conn, "qc.image", False)
    reg = registry.load(conn)
    with pytest.raises(registry.RecipeError, match="disabled"):
        reg.validate_recipe(registry.load_recipe("image_post")["per_deliverable"])


def test_setting_override_and_history(conn):
    reg = registry.load(conn)
    reg.set_enabled(conn, "image.background", False, adapter="cloudflare_flux_schnell", changed_by="admin")
    reloaded = registry.load(conn)
    adapters = {a.name: a.enabled for a in reloaded.get("image.background").adapters}
    assert adapters["cloudflare_flux_schnell"] is False
    hist = conn.execute("SELECT key, value, previous, changed_by FROM setting_history").fetchall()
    assert hist[-1]["key"] == "tool.image.background.adapter.cloudflare_flux_schnell.enabled"
    assert hist[-1]["previous"] == "true" and hist[-1]["value"] == "false"
    assert hist[-1]["changed_by"] == "admin"


def test_bad_yaml_names_the_problem(conn, tmp_path):
    cfg = tmp_path / "config"
    shutil.copytree(settings.DEFAULT_CONFIG, cfg)
    text = (cfg / "tools.yaml").read_text(encoding="utf-8").replace("lane: light", "lane: turbo", 1)
    (cfg / "tools.yaml").write_text(text, encoding="utf-8")
    settings.configure(config=cfg)
    try:
        with pytest.raises(registry.ConfigError, match="image.compose"):
            registry.load(conn)
    finally:
        settings.configure(config=settings.DEFAULT_CONFIG)


def test_list_for_console(conn):
    items = registry.load(conn).list()
    names = [i["name"] for i in items]
    assert "image.background" in names and "social.post" not in names
    bg = next(i for i in items if i["name"] == "image.background")
    assert bg["sends_out"] == "image_prompt" and bg["enabled"] is True
