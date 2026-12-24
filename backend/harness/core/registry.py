"""Tool Registry: the only list of things the harness may do.

Tools are defined in code with the @tool decorator; their defaults live in
config/tools.yaml; Management Console overrides live in the SETTING table.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

from harness import db, settings
from harness.queue import LANE_CAPS

PERMISSIONS = ("auto", "opt_in", "disabled")
REQUIRED = ("version", "description", "lane", "timeout_s", "retry", "adapters", "sends_out", "permission")


class ConfigError(Exception):
    pass


class UnknownTool(KeyError):
    pass


class RecipeError(Exception):
    pass


@dataclass
class AdapterState:
    name: str
    enabled: bool
    permission: str


@dataclass
class ToolSpec:
    name: str
    version: int
    description: str
    input_model: str
    output_model: str
    lane: str
    timeout_s: dict
    retry: dict
    adapters: list[AdapterState]
    sends_out: str
    cost_unit: Any
    cache_key: list
    permission: str
    enabled: bool = True

    def usable(self) -> bool:
        return self.enabled and self.permission != "disabled"

    def enabled_adapters(self) -> list[str]:
        return [a.name for a in self.adapters if a.enabled and a.permission != "disabled"]


@dataclass
class TaskContext:
    conn: sqlite3.Connection
    job_id: str
    task_id: str
    deliverable_id: str | None
    brand_snapshot: dict
    task_dir: Path
    spec: ToolSpec | None = None
    cancelled: Callable[[], bool] = lambda: False
    emit: Callable[[str, dict], None] = lambda type, data: None
    extra: dict = field(default_factory=dict)

    def is_cancelled(self) -> bool:
        return self.cancelled()


_HANDLERS: dict[str, Callable] = {}


def tool(name: str):
    """Register the handler for a tool named in config/tools.yaml."""
    def wrap(fn: Callable) -> Callable:
        _HANDLERS[name] = fn
        return fn
    return wrap


def handler(name: str) -> Callable:
    if name not in _HANDLERS:
        raise UnknownTool(name)
    return _HANDLERS[name]


def _settings(conn: sqlite3.Connection) -> dict[str, Any]:
    return {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT key, value FROM setting WHERE key LIKE 'tool.%'")}


def _parse(name: str, entry: Any, overrides: dict[str, Any]) -> ToolSpec:
    if not isinstance(entry, dict):
        raise ConfigError(f"tools.yaml: {name}: entry must be a mapping")
    missing = [k for k in REQUIRED if k not in entry]
    if missing:
        raise ConfigError(f"tools.yaml: {name}: missing {', '.join(missing)}")
    if entry["lane"] not in LANE_CAPS:
        raise ConfigError(f"tools.yaml: {name}: unknown lane '{entry['lane']}' (use {', '.join(LANE_CAPS)})")
    if entry["permission"] not in PERMISSIONS:
        raise ConfigError(f"tools.yaml: {name}: unknown permission '{entry['permission']}'")
    adapter_perms = entry.get("adapter_permissions") or {}
    adapters = []
    for a in entry["adapters"]:
        perm = adapter_perms.get(a, "auto")
        enabled = overrides.get(f"tool.{name}.adapter.{a}.enabled", perm != "disabled")
        adapters.append(AdapterState(a, bool(enabled), perm))
    return ToolSpec(
        name=name, version=int(entry["version"]), description=entry["description"],
        input_model=entry.get("input", ""), output_model=entry.get("output", ""), lane=entry["lane"],
        timeout_s=entry["timeout_s"], retry=entry["retry"], adapters=adapters, sends_out=entry["sends_out"],
        cost_unit=entry.get("cost_unit"), cache_key=entry.get("cache_key") or [],
        permission=entry["permission"], enabled=bool(overrides.get(f"tool.{name}.enabled", True)),
    )


class Registry:
    def __init__(self, specs: dict[str, ToolSpec]):
        self._specs = specs

    def get(self, name: str) -> ToolSpec:
        if name not in self._specs:
            raise UnknownTool(name)
        return self._specs[name]

    def names(self) -> list[str]:
        return list(self._specs)

    def validate_recipe(self, steps: list[str]) -> None:
        for step in steps:
            if step not in self._specs:
                raise RecipeError(f"recipe names an unknown tool: {step}")
            if not self._specs[step].usable():
                raise RecipeError(f"recipe names a disabled tool: {step}")

    def set_enabled(self, conn: sqlite3.Connection, name: str, enabled: bool,
                    adapter: str | None = None, changed_by: str = "local") -> None:
        spec = self.get(name)
        if adapter is None:
            key, previous = f"tool.{name}.enabled", spec.enabled
        else:
            states = {a.name: a for a in spec.adapters}
            if adapter not in states:
                raise UnknownTool(f"{name}:{adapter}")
            if states[adapter].permission == "disabled" and enabled:
                raise ConfigError(f"{adapter} is disabled in tools.yaml and cannot be enabled from the console")
            key, previous = f"tool.{name}.adapter.{adapter}.enabled", states[adapter].enabled
        set_setting(conn, key, enabled, previous, changed_by)

    def list(self) -> list[dict]:
        out = []
        for s in self._specs.values():
            out.append({
                "name": s.name, "version": s.version, "description": s.description, "lane": s.lane,
                "timeout_s": s.timeout_s, "retry": s.retry, "sends_out": s.sends_out,
                "cost_unit": s.cost_unit, "permission": s.permission, "enabled": s.enabled,
                "adapters": [{"name": a.name, "enabled": a.enabled, "permission": a.permission} for a in s.adapters],
                "has_handler": s.name in _HANDLERS,
            })
        return out


def set_setting(conn: sqlite3.Connection, key: str, value: Any, previous: Any, changed_by: str) -> None:
    stamp = db.now()
    conn.execute(
        "INSERT INTO setting(key, value, previous, changed_by, changed_at) VALUES (?,?,?,?,?)"
        " ON CONFLICT(key) DO UPDATE SET value=excluded.value, previous=excluded.previous,"
        " changed_by=excluded.changed_by, changed_at=excluded.changed_at",
        (key, json.dumps(value), json.dumps(previous), changed_by, stamp),
    )
    conn.execute(
        "INSERT INTO setting_history(key, value, previous, changed_by, changed_at) VALUES (?,?,?,?,?)",
        (key, json.dumps(value), json.dumps(previous), changed_by, stamp),
    )


def load(conn: sqlite3.Connection) -> Registry:
    try:
        raw = settings.load_yaml("tools.yaml")
    except yaml.YAMLError as exc:
        raise ConfigError(f"tools.yaml is not valid YAML: {exc}") from exc
    overrides = _settings(conn)
    return Registry({name: _parse(name, entry, overrides) for name, entry in raw.items()})


def load_recipe(name: str) -> dict:
    recipe = settings.load_yaml(f"recipes/{name}.yaml")
    if "plan" not in recipe or "per_deliverable" not in recipe:
        raise ConfigError(f"recipes/{name}.yaml needs 'plan' and 'per_deliverable'")
    return recipe
