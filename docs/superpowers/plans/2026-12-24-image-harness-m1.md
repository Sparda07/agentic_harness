# Image Harness, Milestone 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local harness that turns one campaign brief into reviewed, on-brand social images (first brand: Sonargaon University), built as the architecture docs describe, with image generation only.

**Architecture:** A thin vertical slice of the full design. All the parts exist from the start, each kept simple: Next.js Studio and Management Console, FastAPI API Server, a separate Job Worker, a SQLite queue with lanes and leases, and the agent core (Tool Registry, Model Gateway, Context Manager, Guardrail Engine). Qwen3 4B in Ollama writes the plan; FLUX.1 schnell on Cloudflare paints a background with no text, falling back to a template background; headless Edge places the logo and all text; Pillow and the QC Engine check the result. Reels, voice, text-only deliverables, product photos and the local CPU generator come in later milestones.

**Tech Stack:** Python 3.12, FastAPI + Uvicorn, Pydantic v2, httpx, PyYAML, Pillow, Playwright (installed Edge, `channel="msedge"`), keyring, tokenizers, pytest · Ollama + `qwen3:4b` · Next.js (App Router) + TypeScript + Tailwind · SQLite (WAL).

**Spec:** `docs/architecture/agent-core.md`, `docs/architecture/high-level-architecture.md`, `docs/workflows/image-generation-workflow.md`, `docs/workflows/complete-content-workflow.md` (stages 1–5, 7, 8), `docs/workflows/error-handling-workflow.md`, `docs/workflows/quality-control-workflow.md`. Brand facts: the user's `sonargaon-university` skill (`references/brand-and-content-guide.md`, `assets/logos/`).

**Commits:** the project is not a git repository and the user has not asked for commits. Each task ends with a test-suite checkpoint instead of a commit.

## Global Constraints

- Studio on `127.0.0.1:3000`, API on `127.0.0.1:8000`, Ollama on `127.0.0.1:11434`. Nothing listens on other interfaces.
- Lanes: `llm` 1, `cpu` 1 and never alongside `llm`, `net` 2, `light` 2.
- Lease 60 s, heartbeat every 15 s, worker poll every 1 s.
- Retries: transient errors 3 tries, backoff 30 s, 120 s, 600 s with random jitter; quota or rate limit: next adapter at once; invalid model output: 2 repair prompts, then the manual plan form; content refusal: 1 rewrite, then next adapter.
- Circuit breaker per provider: opens after 3 consecutive failures, skips the provider for 10 minutes.
- Quota guard: stop at 90% of a free allocation. Cloudflare: 10,000 neurons per day, reset 00:00 UTC; one 1024 × 1024 FLUX.1 schnell image at 4 steps = 57.6 neurons.
- Timeouts: hosted 60 s, local 300 s.
- Model Gateway, planner role: `qwen3:4b`, temperature 0.4, `num_ctx` 8192, `num_predict` 1200, `think: false`, JSON schema in `format`.
- Context budget: hard limit 2,500 tokens. Trim order: examples first, feedback notes second, brand voice detail cut to one line last. If the always-kept parts exceed the limit, the task fails as "brief too long" with the counts.
- Data policies: `local_only`, `hosted_images` (default), `hosted_all`. `local_only` skips every hosted adapter.
- Sizes: 1080 × 1080, 1080 × 1350, 1080 × 1920. Instagram caption at most 2,200 characters and 30 hashtags.
- Bangla copy: share of letters in U+0980–U+09FF at least 0.6 (my call; the docs give the range, not the threshold).
- Claims blocked unless the brand allows them: guaranteed, 100%, best, ১০০%, গ্যারান্টি, সেরা.
- AI makes the picture; the template makes the message. Image prompts ask for no text; brand names, prices and phone numbers are stripped before a prompt leaves the machine.
- Pillow never draws text. All text is drawn by Edge.
- API keys live in Windows Credential Manager via `keyring` (service `ai-harness`). Never in the repository, the database or a log; logs and traces redact them.
- Every file is written to a temporary name and renamed. Every file path a tool touches must resolve inside `data/`.
- Child processes start with argument lists, never shell strings.
- Not registered, so they cannot happen: posting to social media, email, deleting library items, shell commands, arbitrary web access, paid adapters.
- Every deliverable needs human approval. Overriding a blocking QC result needs a written reason.

## Review Focus

1. **Cloudflare token rejected (HTTP 401/403).** Treat it as a configuration error for that adapter: no 3-try backoff, go straight to the next adapter, and show "Cloudflare token rejected" in review and on the Tools screen. Test in Task 8.
2. **Ollama not running, or `qwen3:4b` not pulled.** `llm` tasks wait with the reason and the command `ollama pull qwen3:4b`; the job does not crash and resumes when the model appears. Test in Task 6 and Task 11.
3. **A Bangla headline too long for its box.** The fit script shrinks it down to the minimum size, then reports `overflow: true`; QC blocks and the deliverable is flagged, never silently cut. Test in Task 9.
4. **The worker is killed mid-task.** The lease expires, the task returns to the queue, and the re-run replaces its outputs without creating a second deliverable. Test in Task 2.
5. **Generate clicked twice.** The same `Idempotency-Key` returns the existing job with HTTP 200. Test in Task 12.

---

## File structure

```text
backend/
  pyproject.toml
  harness/
    settings.py            paths, ports, config loading
    db.py, schema.sql      SQLite (WAL, busy timeout), migrations
    filestore.py           atomic writes, data/ path guard
    secrets.py             keyring access, redaction
    models.py              Pydantic: CampaignBrief, ContentPlan, ImageDeliverableSpec, ...
    events.py              JOB_EVENT writes and reads (for SSE)
    queue.py               tasks, dependencies, claim, lease, retry, cancel
    core/registry.py       Tool Registry
    core/guardrails.py     Guardrail Engine
    core/context.py        Context Manager
    core/gateway.py        Model Gateway
    brand/profile.py       brand profile model and repository
    brand/context_builder.py   four packs + snapshot
    tools/plan.py          plan.concepts, plan.details, plan.repair
    tools/image.py         image.background, image.compose
    tools/qc.py            qc.image
    providers/router.py, breaker.py, cloudflare.py, hf.py, template_bg.py
    render/renderer.py     Playwright + Edge
    imaging/processor.py   Pillow
    orchestrator.py        recipe → task graph
    worker.py              worker process
    api/app.py, api/routes_*.py
  tests/
  scripts/import_secrets.py, seed_su_brand.py
config/
  tools.yaml, models.yaml, guardrails.yaml, platform_limits.yaml
  recipes/image_post.yaml
  prompts/planner_concepts_v1.md, planner_details_v1.md, planner_repair_v1.md
templates/
  post_classic/ (template.html, template.css, fit.js, slots.json)
studio/                    Next.js app
start.ps1                  starts API, worker, Studio
data/                      created at runtime, never shared
```

---

### Task 1: Foundations: settings, database, file store, secrets

**Files:**
- Create: `backend/pyproject.toml`, `backend/harness/settings.py`, `backend/harness/db.py`, `backend/harness/schema.sql`, `backend/harness/filestore.py`, `backend/harness/secrets.py`, `backend/harness/events.py`, `backend/scripts/import_secrets.py`
- Test: `backend/tests/test_foundations.py`

**Interfaces:**
- Produces: `settings.ROOT`, `settings.DATA`, `settings.CONFIG`, `settings.load_yaml(name) -> dict`; `db.connect() -> sqlite3.Connection` (row factory dict-like, WAL, `busy_timeout=5000`, foreign keys on); `db.migrate(conn)`; `filestore.write_atomic(path: Path, data: bytes) -> Path`; `filestore.inside_data(path: Path) -> Path` (raises `PathOutsideData`); `filestore.job_dir(job_id)`, `task_dir(job_id, task_id)`, `deliverable_dir(job_id, deliverable_id)`, `library_dir(brand_id, deliverable_id)`; `secrets.get(name) -> str | None`, `secrets.set(name, value)`, `secrets.redact(text) -> str`; `events.emit(conn, job_id, type, data)`, `events.since(conn, job_id, last_id) -> list[dict]`.
- Tables: every table in the high-level data model (BRAND, BRAND_ASSET, CAMPAIGN, JOB, TASK, TASK_DEPENDENCY, DELIVERABLE, ASSET, REVIEW_EVENT, PROVIDER_CALL, GUARDRAIL_EVENT, FEEDBACK_NOTE, SETTING), plus `JOB_EVENT(id INTEGER PK AUTOINCREMENT, job_id, type, data JSON, at)` for SSE catch-up (my call: the docs require catch-up from stored events but name no table). TASK adds `run_after`, `deliverable_id`, `cancel_requested` is on JOB. JOB adds `fingerprint`, `settings_version`, `needs` (reason text when waiting on a human or a model).

- [ ] **Step 1: Write the failing tests** `test_wal_mode` (`PRAGMA journal_mode` == `wal`), `test_all_tables_exist` (the 14 names), `test_write_atomic_leaves_no_temp` (no `*.tmp` left, content equal), `test_inside_data_rejects_escape` (`data/../x` raises `PathOutsideData`), `test_redact_hides_known_secret` (a value stored with `secrets.set` is replaced by `***` in `redact`), `test_events_since` (three emits, `since(last_id=1)` returns two).
- [ ] **Step 2: Run** `pytest backend/tests/test_foundations.py -v`. Expected: FAIL (modules missing).
- [ ] **Step 3: Implement.** `secrets` uses `keyring` service `ai-harness`; tests use the in-memory keyring backend (`keyring.backends.null` is not enough; set a small fake backend in `conftest.py`). `import_secrets.py` reads a text file given as an argument, finds the Bearer token (`Authorization: Bearer <token>`) and the 32-hex account id, stores them as `cloudflare_api_token` and `cloudflare_account_id`, and prints only "stored" or "not found" per name, never a value.
- [ ] **Step 4: Run** the tests. Expected: PASS.

### Task 2: Job queue with lanes, leases, retries and cancel

**Files:**
- Create: `backend/harness/queue.py`
- Test: `backend/tests/test_queue.py`

**Interfaces:**
- Consumes: `db.connect`, `events.emit`.
- Produces: `queue.add_task(conn, job_id, type, lane, input: dict, depends_on: list[str] = [], deliverable_id=None) -> str` (status `waiting` if it has unfinished dependencies, else `queued`); `queue.claim(conn, lane, worker_id) -> dict | None` (one atomic `UPDATE … RETURNING`, honours lane caps from `LANE_CAPS = {"llm":1,"cpu":1,"net":2,"light":2}`, refuses `cpu` while an `llm` task runs and vice versa, sets `lease_until = now + 60 s`, `attempts += 1`); `queue.heartbeat(conn, task_id)`; `queue.succeed(conn, task_id, output: dict)` (releases dependents whose dependencies all succeeded); `queue.fail(conn, task_id, error: str, kind: Literal["transient","quota","permanent","invalid_output","refusal","resource"])` (transient with attempts < 3 → `retry_wait` with `run_after` = backoff 30/120/600 s ± 10% jitter; otherwise `failed`, and waiting dependents become `failed` with "upstream failed"); `queue.requeue_expired(conn) -> int`; `queue.cancel_job(conn, job_id)` (waiting and queued tasks → `cancelled`, running → `cancelling`); `queue.wait(conn, task_id, reason)` (back to `queued` with `run_after` +30 s and the reason on JOB.needs).
- Task statuses: waiting, queued, running, retry_wait, succeeded, failed, cancelling, cancelled.

- [ ] **Step 1: Write the failing tests**: `test_dependency_release`, `test_lane_cap_net_two` (third claim on `net` returns None), `test_cpu_not_with_llm`, `test_transient_backoff_then_failed` (attempt 1 → retry_wait, `run_after` between 27 and 33 s ahead; after the 3rd attempt → failed), `test_failed_dependency_fails_dependents`, `test_expired_lease_requeued_and_rerun_replaces_output` (Review Focus 4: set `lease_until` in the past, `requeue_expired` returns 1, a second claim succeeds, `succeed` twice leaves one output row), `test_cancel_job`.
- [ ] **Step 2: Run** `pytest backend/tests/test_queue.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `queue.py` with the signatures above. Times in UTC ISO strings.
- [ ] **Step 4: Run** the tests. Expected: PASS.

### Task 3: Tool Registry and recipes

**Files:**
- Create: `backend/harness/core/registry.py`, `config/tools.yaml`, `config/recipes/image_post.yaml`
- Test: `backend/tests/test_registry.py`

**Interfaces:**
- Produces: decorator `@tool("image.background")` registering a handler `fn(ctx: TaskContext, input: BaseModel) -> BaseModel`; `ToolSpec` (name, version, description, input_model, output_model, lane, timeout_s, retry, adapters: list[AdapterState], sends_out, cache_key, permission, enabled); `registry.load(conn) -> Registry` (code + `config/tools.yaml` + SETTING overrides keyed `tool.<name>.enabled`, `tool.<name>.adapter.<adapter>.enabled`); `Registry.get(name) -> ToolSpec` (raises `UnknownTool`); `Registry.validate_recipe(recipe: list[str])` (raises `RecipeError` naming the unknown or disabled tool); `Registry.set_enabled(conn, name, enabled, adapter=None, changed_by="local")` (writes SETTING with old value); `Registry.list() -> list[dict]` for the console.
- MVP tools in this milestone: `plan.concepts`, `plan.details`, `plan.repair` (lane llm), `image.background` (lane net; adapters `cloudflare_flux_schnell`, `hf_inference`, `local_cpu_sd15_lcm` with permission `disabled`, `template_background`), `image.compose` (light), `qc.image` (light). The values for `image.background` are the YAML example in agent-core.md, verbatim.
- Recipe `image_post`: `[plan.concepts, plan.details, image.background, image.compose, qc.image]`.
- `TaskContext` (dataclass): conn, job_id, task_id, deliverable_id, brand_snapshot, task_dir, is_cancelled() -> bool, emit(type, data).

- [ ] **Step 1: Write the failing tests**: `test_yaml_values_loaded` (`image.background` timeout hosted 60, local 300; retry backoff [30,120,600]; permission auto), `test_unknown_tool_in_recipe_rejected`, `test_disabled_tool_in_recipe_rejected`, `test_setting_override_and_history` (disable writes SETTING with previous value; reload sees it), `test_bad_yaml_names_the_problem` (error message contains the tool name).
- [ ] **Step 2: Run** `pytest backend/tests/test_registry.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.

### Task 4: Guardrail Engine

**Files:**
- Create: `backend/harness/core/guardrails.py`, `config/guardrails.yaml`
- Test: `backend/tests/test_guardrails.py`

**Interfaces:**
- Produces: `Result(outcome: Literal["pass","block","repair","warn"], rule: str, evidence: dict)`; `Guardrails(conn, rules: dict, brand_snapshot: dict)` with `check_input(brief: CampaignBrief) -> list[Result]`, `check_plan(plan: ContentPlan, brief) -> list[Result]` (outcome `repair` for fixable rule violations), `check_tool(spec: ToolSpec, adapter: str | None, input: BaseModel, usage: UsageSnapshot) -> Result`, `record(job_id, results, checkpoint, task_id=None, deliverable_id=None)` (stores every non-pass result as GUARDRAIL_EVENT), `override(deliverable_id, rule, reason)` (empty reason raises `ValueError`; stores result `override`).
- Every rule runs inside a wrapper: an exception in a blocking rule returns `block` with `evidence={"error": ...}`; in a warning rule, `warn` (fail closed).
- Plan rules: `locked_text_exact`, `slot_lengths` (limits from `config/platform_limits.yaml` and the template's `slots.json`), `bangla_share` (≥ 0.6 for `bn` fields), `banned_words` (global + brand, case-insensitive, Bangla substring match), `claims_policy` (the six words, unless in the brand's `allowed_claims`), `no_new_facts` (every number, date, percentage, phone number and web address in copy must appear in the brief or the brand's `facts`; Bangla digits normalised to ASCII before comparing), `image_prompt_clean` (no brand name, no price or phone pattern, contains "no text").
- Tool rules: registered and enabled; input validates; data policy allows `sends_out` (`local_only` refuses any adapter marked hosted); quota guard (usage ≥ 90% of the allocation refuses); paths inside `data/`.

- [ ] **Step 1: Write the failing tests**: `test_bangla_share_low_repairs`, `test_banned_word_chhar_blocked` (brand rule "ছাড়"), `test_claim_sera_blocked_unless_allowed`, `test_no_new_facts_flags_invented_number` ("৫০% স্কলারশিপ" with no 50 in brief or facts → repair; with "50%" in facts → pass), `test_locked_text_missing`, `test_image_prompt_with_brand_name`, `test_local_only_refuses_hosted_adapter`, `test_quota_guard_at_90_percent` (9,000 of 10,000 used → refused), `test_crashing_blocking_rule_fails_closed`, `test_override_requires_reason`, `test_non_pass_results_recorded`.
- [ ] **Step 2: Run** `pytest backend/tests/test_guardrails.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.

### Task 5: Brand profile, Brand Context Builder and the Sonargaon University seed

**Files:**
- Create: `backend/harness/models.py` (brief, plan and brand models), `backend/harness/brand/profile.py`, `backend/harness/brand/context_builder.py`, `backend/scripts/seed_su_brand.py`
- Test: `backend/tests/test_brand.py`

**Interfaces:**
- Produces: `CampaignBrief` (brand_id, product, objective ∈ awareness|engagement|leads|sales|event_signups, audience, platforms ⊆ facebook|instagram|linkedin, language ∈ bn|en|both, tone: str|None, message, cta, locked_text: list[str], visual_source ∈ ai_scene|template_only, post_count 1–3); `BrandProfile` (identity {company_name, brand_name, description, facts: list[str]}, visual {logo_light, logo_dark, colors {primary, secondary, accent, text_on_dark, text_on_light}, gradient [from,to], fonts {display, body, bangla}, template_id}, voice {tone_words, style, avoid_words, emoji_policy}, audience, guidelines {do, dont, banned_words, allowed_claims, required_lines}, visual_style {style_words, negative_words}, data_policy, examples: list[dict]); `brand.get(conn, id)`, `brand.save(conn, profile)` (increments `profile_version`); `build_packs(profile, brief, feedback_notes) -> BrandSnapshot` with `llm_pack`, `image_style_pack` (no brand name, no facts), `render_pack` (absolute logo and font paths, hex colours, template id), `qc_rules`, `profile_version`.
- SU seed values come from the brand guide: colours `#2B3175` and `#CC1579`, gradient `#323075 → #CC1579`, fonts Poppins and Hind Siliguri, tone inspirational with mixed Bangla-English, banned words "ছাড়", "discount", "ডিসকাউন্ট", "ডিস্কাউন্ট", blocked claims including "100% job placement" and "guaranteed admission", facts from the Quick Reference that are safe to print (Hotline 16701, su.edu.bd, Estd. 2012, UGC ID 97, UGC & Govt. Approved, 21,000+ alumni, 350+ faculty), data policy `hosted_images`. Logos copied from the skill's `assets/logos/su-horizontal-lockup-color.png` and `su-horizontal-lockup-white.png`. Fonts: Hind Siliguri and Poppins TTFs (SIL OFL) downloaded once from the google/fonts repository into `data/brands/su/fonts/`; if the download fails, the template falls back to the Windows font Nirmala UI and QC warns.

- [ ] **Step 1: Write the failing tests**: `test_image_pack_has_no_brand_name_or_facts`, `test_render_pack_paths_exist_after_seed` (seed into a temp data dir), `test_profile_version_increments`, `test_brief_rejects_unknown_platform`.
- [ ] **Step 2: Run** `pytest backend/tests/test_brand.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement**, then run `python backend/scripts/seed_su_brand.py` against the real `data/`.
- [ ] **Step 4: Run.** Expected: PASS, and `data/brands/su/logo/` holds both logos.

### Task 6: Context Manager and Model Gateway

**Files:**
- Create: `backend/harness/core/context.py`, `backend/harness/core/gateway.py`, `config/models.yaml`, `config/prompts/planner_concepts_v1.md`, `config/prompts/planner_details_v1.md`, `config/prompts/planner_repair_v1.md`
- Test: `backend/tests/test_context.py`, `backend/tests/test_gateway.py`

**Interfaces:**
- Produces: `ContextManager.build(role: str, template: str, parts: PromptParts) -> BuiltPrompt` where `PromptParts` has `system_schema`, `brief`, `rules`, `task_slice` (always kept) and `examples`, `feedback`, `voice_detail` (trimmable); `BuiltPrompt(messages: list[dict], tokens: int, trimmed: list[str], template_version: str, sha256: str)`; raises `BriefTooLong(counts: dict)`; `ContextManager.save(built, task_dir)` writes `prompt.json`; token counting via `tokenizers` with `data/models/qwen3-tokenizer.json`, else `estimate = ceil(len(text) / 2.5)` for Bangla-heavy and `/ 3.5` otherwise (my call for "conservative"). Uploaded or pasted text goes inside a `<data>` block.
- `ModelGateway.chat(role, built: BuiltPrompt, schema: dict, task_id) -> GatewayResult(content: str, model: str, digest: str, tokens_in, tokens_out, prompt_ms, gen_ms)`; writes PROVIDER_CALL; `ModelGateway.health(role) -> Health(ok, reason, fix_command)`; `ModelGateway.unload(role)` (`keep_alive: 0`). Raises `ModelUnavailable(reason, fix_command)` when Ollama is down or the model is missing. Ollama `POST /api/chat` with `stream: false`, `format: schema`, `think: false`, `options {temperature 0.4, num_ctx 8192, num_predict 1200}`; digest from `GET /api/tags`.

- [ ] **Step 1: Write the failing tests**: `test_trim_order` (an over-budget prompt drops examples first, then feedback, then shortens voice to one line; `trimmed` == ["examples","feedback","voice_detail"]), `test_brief_too_long_raises_with_counts`, `test_prompt_json_saved_with_hash`, `test_estimate_used_without_tokenizer`, `test_gateway_sends_role_settings` (httpx MockTransport asserts body fields), `test_gateway_records_digest_and_tokens`, `test_model_missing_gives_pull_command` (Review Focus 2: tags list without `qwen3:4b` → `ModelUnavailable.fix_command == "ollama pull qwen3:4b"`), `test_ollama_down_is_unavailable`.
- [ ] **Step 2: Run** `pytest backend/tests/test_context.py backend/tests/test_gateway.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** Download the Qwen3 tokenizer file once (`Qwen/Qwen3-4B`, `tokenizer.json`) into `data/models/`.
- [ ] **Step 4: Run.** Expected: PASS.

### Task 7: Planning tools

**Files:**
- Create: `backend/harness/tools/plan.py`; extend `backend/harness/models.py` with `Concept`, `ConceptSet`, `ImageDeliverableSpec`, `ContentPlan`
- Test: `backend/tests/test_plan_tools.py`

**Interfaces:**
- Consumes: Task 3 decorator, Task 4 `check_plan`, Task 6 `ContextManager`, `ModelGateway`.
- Produces: `ImageDeliverableSpec` (id, platform, size, language, headline, subline, cta, visual_source, image_prompt, negative_prompt, caption, hashtags); `ContentPlan(concept: Concept, deliverables: list[ImageDeliverableSpec])`; tools `plan.concepts` (3 concepts, picks one) and `plan.details` (one deliverable per requested post and platform size). After each LLM answer: schema parse, then `check_plan`; on `repair` results, call `plan.repair` with the schema, the exact errors and the faulty output (no examples), at most 2 times; still failing → JOB.needs = "plan_form" and the task ends `failed` with kind `invalid_output`. On success, writes `data/jobs/{job_id}/plan.json` and creates one DELIVERABLE row per spec (status `generating`). `ModelUnavailable` → `queue.wait` with the reason.
- `build_fallback_plan(brief) -> ContentPlan` prefilled from the brief (headline = message, cta = cta, template-only visual) for the Studio form.

- [ ] **Step 1: Write the failing tests** (fake gateway returning canned JSON): `test_valid_plan_creates_deliverables`, `test_repair_called_with_errors_then_passes`, `test_two_failed_repairs_need_plan_form`, `test_model_unavailable_makes_task_wait`, `test_fallback_plan_uses_brief_text`.
- [ ] **Step 2: Run** `pytest backend/tests/test_plan_tools.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.

### Task 8: Image Provider Router and adapters

**Files:**
- Create: `backend/harness/providers/router.py`, `breaker.py`, `cloudflare.py`, `hf.py`, `template_bg.py`; `image.background` handler in `backend/harness/tools/image.py`
- Test: `backend/tests/test_router.py`

**Interfaces:**
- Produces: `Adapter` protocol: `name`, `hosted: bool`, `cost_unit`, `configured() -> bool`, `generate(prompt, negative, seed, size) -> RawImage(bytes, mime, width, height, model, units)`; errors `TransientError`, `QuotaError`, `RefusalError`, `ConfigError` (401/403 or missing key). `Router.generate(req: ImageBackgroundInput, ctx) -> ImageAsset(path, width, height, provider, model, seed, fallback_note: str | None)`.
- Router order of decisions is the six steps in image-generation-workflow.md "How the router decides": data policy, open breaker, usage ≥ 90%, call with timeout, retry once on transient then next, quota → next at once. `ConfigError` → next at once and the adapter shows "token rejected" (Review Focus 1). Cache under `data/cache/images/{sha256(provider, model, prompt, negative, seed, size, steps)}.png`. Every call logs PROVIDER_CALL with outcome, latency and units. When every AI adapter is skipped, `template_background` returns a brand-gradient PNG and `fallback_note` says why, e.g. "Template background (Cloudflare quota used)".
- Cloudflare: `POST https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/black-forest-labs/flux-1-schnell`, JSON `{prompt, steps: 4, seed}`, response `result.image` base64 JPEG; units 57.6 per call; usage for the quota guard = sum of today's units since 00:00 UTC. Check the request fields against Cloudflare's current model page while implementing.
- HF adapter: `configured()` is false without an `hf_token` secret, so it is skipped in this milestone; the code path exists.

- [ ] **Step 1: Write the failing tests** (httpx MockTransport): `test_cloudflare_success_logged`, `test_quota_429_moves_on_at_once`, `test_5xx_retries_once_then_next`, `test_401_is_config_error_no_retry`, `test_breaker_opens_after_three_failures`, `test_local_only_goes_to_template`, `test_cache_hit_costs_nothing`, `test_usage_guard_skips_at_90_percent`, `test_fallback_note_names_reason`.
- [ ] **Step 2: Run** `pytest backend/tests/test_router.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS. Then one live call with the stored token (prints only status and image size).

### Task 9: Image Processor, Template Renderer and the first template

**Files:**
- Create: `backend/harness/imaging/processor.py`, `backend/harness/render/renderer.py`, `templates/post_classic/template.html`, `template.css`, `fit.js`, `slots.json`; `image.compose` handler in `backend/harness/tools/image.py`
- Test: `backend/tests/test_render.py`

**Interfaces:**
- Produces: `processor.verify(path) -> ImageInfo` (decodes, ≥ 512 px, not blank: pixel standard deviation > 8, my call for the threshold); `processor.crop_to(path, width, height, focus=(0.5, 0.5)) -> Path`; `Renderer.render(template_id, slots: dict, render_pack, size: tuple[int,int], out: Path) -> LayoutReport(overflow: bool, font_sizes: dict, logo_box: [x,y,w,h], text_boxes: dict)`. One Edge instance per worker, restarted once on crash, then the task fails with the error.
- Slots: `logo`, `headline`, `subline`, `cta`, `image`, `badge`, `footer`. `fit.js` shrinks each text slot until it fits, down to a minimum (headline 40 px), then sets `window.__layout`. Safe zones from `config/platform_limits.yaml`. Fonts by `@font-face` from render-pack paths; Bangla fallback chain Hind Siliguri → Noto Sans Bengali → Nirmala UI.
- `image.compose`: crop the background to each size, render each size from the template (never scaled), write `data/jobs/{job}/deliverables/{id}/{platform}_{w}x{h}.png`, record ASSET rows with sha256, store the layout report.

- [ ] **Step 1: Write the failing tests**: `test_render_exact_size` (1080 × 1350 PNG), `test_bangla_headline_renders` (a conjunct headline "ভর্তি চলছে, স্বপ্ন গড়ো" renders; output not blank), `test_long_headline_reports_overflow` (Review Focus 3: 200-character headline → `overflow` true and font size equals the minimum), `test_logo_box_reported`, `test_blank_image_rejected_by_verify`.
- [ ] **Step 2: Run** `pytest backend/tests/test_render.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.** Run `playwright` against the installed Edge (`channel="msedge"`); no browser download.
- [ ] **Step 4: Run.** Expected: PASS.

### Task 10: Image QC and the deliverable lifecycle

**Files:**
- Create: `backend/harness/tools/qc.py`
- Test: `backend/tests/test_qc.py`

**Interfaces:**
- Produces: `qc.image` handler returning `QCReport(checks: list[Check(name, severity: Literal["blocking","warning","human"], passed: bool, evidence)])`, saved as `qc_report.json` and on DELIVERABLE.qc_report. Checks are the "Image checks" table: decodes, exact size, not blank, logo present (pixels in `logo_box` differ from the background crop by mean absolute difference > 10, my call), text fits (`overflow`), brand palette (warning), banned words in rendered text, picture quality (human).
- Lifecycle: all pass or only warnings → `pending_review`; a blocking picture failure → regenerate the background with a new seed (at most 2), then `pending_review` with the block flagged; a blocking layout or text failure → `pending_review` flagged for edit. Statuses follow the Stage 8 state diagram.

- [ ] **Step 1: Write the failing tests**: `test_all_pass_goes_to_review`, `test_overflow_flags_for_edit`, `test_blank_picture_regenerates_then_flags` (third failure stops), `test_palette_mismatch_is_warning_only`, `test_banned_word_in_text_blocks`.
- [ ] **Step 2: Run** `pytest backend/tests/test_qc.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.

### Task 11: Orchestrator, worker and the end-to-end run with fakes

**Files:**
- Create: `backend/harness/orchestrator.py`, `backend/harness/worker.py`
- Test: `backend/tests/test_end_to_end.py`

**Interfaces:**
- Produces: `orchestrator.start_job(conn, job_id)` (validates the `image_post` recipe, adds `plan.concepts` → `plan.details`); after `plan.details` succeeds, `orchestrator.expand(conn, job_id, plan)` adds per deliverable `image.background` → `image.compose` → `qc.image`; `orchestrator.job_status(conn, job_id)` derives running, needs_review, completed, partially_failed, failed, cancelled; `worker.main()` (one thread per lane slot, poll every 1 s, `requeue_expired` each loop, heartbeat thread every 15 s, checks cancel between steps, runs guardrail tool check before every handler, maps exceptions to error kinds, emits `task_started`, `task_succeeded`, `task_failed`, `deliverable_ready`, `job_completed`). Worker refuses to start on invalid tool configuration and prints the reason; the API keeps running.
- Step limit per job: twice the number of tasks in its graph.

- [ ] **Step 1: Write the failing tests** with a fake gateway and a fake image adapter: `test_one_brief_to_pending_review` (two deliverables reach `pending_review`, files exist, events in order), `test_ollama_down_then_up_resumes` (Review Focus 2), `test_cancel_mid_job`, `test_failed_image_does_not_block_other_deliverable`.
- [ ] **Step 2: Run** `pytest backend/tests/test_end_to_end.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the whole suite: `pytest backend/tests -v`. Expected: PASS.

### Task 12: API Server, including the management endpoints

**Files:**
- Create: `backend/harness/api/app.py`, `routes_brands.py`, `routes_campaigns.py`, `routes_jobs.py`, `routes_deliverables.py`, `routes_system.py`
- Test: `backend/tests/test_api.py`

**Interfaces:**
- Routes: the MVP API surface table in high-level-architecture.md, minus reel-only parts: brands (GET list, GET one, PUT), campaigns (POST runs checkpoint 1 and returns field messages with 422), `POST /campaigns/{id}/jobs` (requires `Idempotency-Key`; 202 new, 200 existing; fingerprint match on a queued or running job returns 409 with the job id unless `?force=true`), `GET /jobs`, `GET /jobs/{id}`, `GET /jobs/{id}/events` (SSE, honours `Last-Event-ID`), `POST /jobs/{id}/cancel`, `POST /jobs/{id}/plan` (manual plan form), `GET /deliverables/{id}`, `PATCH /deliverables/{id}` (headline, subline, cta, caption, hashtags, `remember: bool` creates a FEEDBACK_NOTE; queues `image.compose` + `qc.image` only), `POST /deliverables/{id}/regenerate` (`part: background|all`, new seed), `POST /deliverables/{id}/approve` (`override_reason` required when a blocking check failed; copies files to the library with `provenance.json`), `POST /deliverables/{id}/reject`, `GET /assets/{id}/file`, `GET /jobs/{id}/download` (ZIP with images and `captions.txt`), `GET /library`, `GET /system/health` (Ollama, model, Edge, disk, RAM, Cloudflare configured), `GET /system/usage` (neurons today, images per provider), `GET /system/tools`, `PATCH /system/tools/{name}`, `GET /system/models`, `GET /system/guardrails` (rules + last 100 events), `GET /jobs/{id}/trace`, `GET /system/settings/history`, `GET /system/prompts`.
- CORS: only `http://127.0.0.1:3000` and `http://localhost:3000`. Every response passes through `secrets.redact`.

- [ ] **Step 1: Write the failing tests** (FastAPI TestClient): `test_brief_field_errors`, `test_idempotent_double_submit` (Review Focus 5), `test_fingerprint_conflict_409`, `test_sse_catch_up_from_last_event_id`, `test_patch_rerenders_without_new_background`, `test_approve_blocked_needs_reason`, `test_approve_copies_to_library_with_provenance`, `test_download_zip_contents`, `test_tools_toggle_writes_history`, `test_responses_redact_secret`.
- [ ] **Step 2: Run** `pytest backend/tests/test_api.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the whole suite. Expected: PASS.

### Task 13: Content Studio and Management Console

**Files:**
- Create: `studio/` (Next.js App Router, TypeScript, Tailwind)
- Pages: `/` (campaigns and jobs), `/new` (brief form), `/jobs/[id]` (live progress over SSE, previews in a phone frame and at true size, QC report, edit fields with "remember this", regenerate background, approve or reject, download ZIP, reminder to check platform AI-labelling rules, fallback notes shown), `/jobs/[id]/plan` (manual plan form), `/library`, `/brands/[id]` (profile view), `/manage` with tabs Jobs and queue, Tools, Models, Guardrails, Usage, Traces, Prompts, System.
- UI language: Bangla labels with English technical terms (my call: the user works in Bangla). Fonts: Hind Siliguri for Bangla UI.

- [ ] **Step 1:** `npm run build` passes with no type errors.
- [ ] **Step 2:** With the API running, load each page with Playwright and Edge and take a screenshot; no console errors; the brief form submits and the job page shows live events.

### Task 14: Start script and the first real Sonargaon University post

**Files:**
- Create: `start.ps1` (starts Ollama if needed, the API on 127.0.0.1:8000, the worker, and the Studio production server on 127.0.0.1:3000), `README.md` at the project root (how to start, where the token lives, what each screen does)

- [ ] **Step 1:** `ollama pull qwen3:4b`; `python backend/scripts/import_secrets.py docs/aiapi.txt` (prints "stored" twice).
- [ ] **Step 2:** Start everything, submit a Bangla SU admission brief from the Studio, and wait for `pending_review`.
- [ ] **Step 3:** Expected: at least one 1080 × 1350 PNG with the SU logo, Bangla headline rendered correctly, a Cloudflare background (or a template background with the reason shown), a QC report, a trace on the Traces screen, neuron usage on the Usage screen. Approve it and find it in the library.
