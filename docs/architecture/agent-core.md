# Agent core: tools, models, context, guardrails and management

> AI Content Generation Harness · architecture blueprint · draft 0.1 · reviewed 23 December 2026

## Purpose

This document describes the five parts that make the harness a controlled agent and not just a chain of scripts:

1. **Tool Registry**: the only list of things the harness is allowed to do.
2. **Models**: which AI model does which job, and the **Model Gateway** that every model call goes through.
3. **Context management**: what each model call is told, kept small enough for a laptop CPU.
4. **Guardrails**: the checks before and after every step, and what happens when one fails.
5. **Management system**: the screens and settings people use to see and control all of the above.

All five are Python modules inside the backend, plus one area of the Content Studio. None of them is a new process, so the runtime topology and memory budget in [high-level-architecture.md](high-level-architecture.md) do not change.

## How agentic the harness is

The harness is a **bounded agent**. The model decides *what to say* and *which allowed option to use*. Registered tools decide *how it is made*. The model never runs a tool itself, never writes a file and never loops without limit.

| Where the model decides | What it may choose | Limits |
|---|---|---|
| Planning (`plan.concepts`, `plan.details`) | Concept, copy, hashtags, image prompts, storyboard, and the visual source per deliverable from the options the brief allows | JSON schema; two repair attempts; then the manual plan form |
| Repair after a failed check (`plan.repair`, `text.shorten`) | One repair action from the short list the registry offers for that failure: rewrite a field, shorten a line, write a new image prompt | At most two repairs per task, then a human decides |
| Regeneration from review | Only the content of the part the user asked to regenerate | The user chooses what to regenerate, not the model |
| Never | Providers, spending, publishing, deleting, shell commands, arbitrary web access | These tools do not exist in the registry |

**Why bounded and not a free-running agent loop.** Each LLM call takes from about 30 seconds to a few minutes on this CPU (estimate). A loop that thinks, calls a tool, looks at the result and repeats would take far longer per asset. With a 4B model it would also go wrong more often. Fixed recipes with model-filled content give most of the value at a fraction of the time and risk. A step limit per job (for example twice the number of tasks in its task graph, counting repairs and regenerations) and the per-task attempt limits in [error-handling-workflow.md](../workflows/error-handling-workflow.md) stop any runaway.

## The agent core at a glance

```mermaid
flowchart TB
    %% Agent core: tool registry, models, context, guardrails and management. Explained in docs/architecture/agent-core.md
    mgmt["Management Console<br/>jobs · tools · models · rules · usage · traces"]
    orch["Orchestrator<br/>recipe → task graph"]
    worker["Job Worker<br/>runs each task"]
    db[("SQLite<br/>tasks · settings · traces<br/>guardrail decisions")]
    reg["Tool Registry<br/>name · schemas · lane<br/>policy · adapters"]
    guard["Guardrail Engine<br/>input · plan · tool · output"]
    ctx["Context Manager<br/>prompt within a token budget"]
    adapters["Tool adapters<br/>Image Provider Router · Template Renderer<br/>Pillow · FFmpeg · QC Engine"]
    gw["Model Gateway<br/>role → model · parameters · health"]
    eng["Local model engines<br/>Ollama · Piper"]

    mgmt <-- "settings · status · traces" --> db
    orch -- "task graph" --> db
    orch -- "only registered tools" --> reg
    worker <-- "claim task · write trace" --> db
    worker -- "1 · look up tool" --> reg
    worker -- "2 · check before and after" --> guard
    worker -- "3a · LLM task" --> ctx
    worker -- "3b · other tasks" --> adapters
    ctx -- "prompt" --> gw
    gw --> eng

    classDef fe fill:#E3F2FD,stroke:#1565C0,color:#0D47A1
    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef store fill:#ECEFF1,stroke:#455A64,color:#263238

    class mgmt fe
    class orch,worker,reg,guard,ctx,gw be
    class eng ailocal
    class adapters proc
    class db store
```

How one task runs:

1. The **Orchestrator** builds the task graph from **recipes**: one per deliverable type, each an ordered list of registered tool names. A recipe that names an unknown or disabled tool is rejected before the job starts.
2. The **Job Worker** claims a task and looks up its tool in the **Tool Registry**: schemas, lane, timeout, retry policy, adapters, data policy.
3. The **Guardrail Engine** checks the call before it runs (checkpoint 3 below).
4. For an LLM task, the **Context Manager** builds the prompt within its token budget, and the **Model Gateway** sends it to the right model with the right settings. Other tasks go to their adapter: Image Provider Router, Template Renderer, Pillow, FFmpeg or the QC Engine.
5. The Guardrail Engine checks the result (checkpoints 2 and 4). The worker writes the output, a trace and any guardrail decision to SQLite.
6. The **Management Console** reads status, usage and traces, and writes settings that the registry, gateway and guardrails use.

## 1 · Tool Registry

Every task type in [complete-content-workflow.md](../workflows/complete-content-workflow.md) is a registered tool. If something is not in the registry, the harness cannot do it.

### What a tool entry holds

| Field | Example for `image.background` | Why it is there |
|---|---|---|
| Name and version | `image.background`, version 1 | Tasks and recipes refer to tools by name; the version goes into provenance |
| Description | "Background picture with no text, for a template" | Shown in the Management Console; a short form is given to the model where it may choose |
| Input schema | prompt, negative prompt, size, seed, brand id | Validated before the call (Pydantic) |
| Output schema | file path, width, height, provider, model, seed | Validated after the call |
| Lane | `net` for hosted, `cpu` for the local generator | Concurrency limits on four cores |
| Timeout | 60 s hosted, 5 min local | The same values as the error-handling workflow |
| Retry policy | Transient errors: 3 tries with backoff 30 s, 2 min, 10 min; quota errors: next adapter at once | Consistent retries everywhere |
| Adapters, in order | Cloudflare Workers AI → Hugging Face → Local CPU Generator → template background | The fallback chain lives in one place |
| Data that leaves the machine | Image prompt text only | Checked against the brand's data policy before every call |
| Cost unit | Cloudflare neurons; Hugging Face credit | Quota guard and the usage screen |
| Cache key | prompt, negative prompt, model, size, seed | A repeat call reuses the stored file |
| Permission | `auto`, `opt_in` (a brand must enable it, for example paid adapters) or `disabled` | Nothing expensive or risky runs by default |
| Health check | A cheap test call or ping | Feeds the circuit breaker |

Tools are defined in code (a decorator on each adapter function). Their defaults live in `config/tools.yaml`; overrides made in the Management Console are stored in SQLite. Example entry:

```yaml
image.background:
  version: 1
  description: Background picture with no text, for a template
  input: ImageBackgroundInput        # Pydantic model
  output: ImageAsset
  lane: net                          # cpu when the local generator is used
  timeout_s: {hosted: 60, local: 300}
  retry: {transient: 3, backoff_s: [30, 120, 600], on_quota: next_adapter}
  adapters: [cloudflare_flux_schnell, hf_inference, local_cpu_sd15_lcm, template_background]
  sends_out: image_prompt
  cache_key: [prompt, negative_prompt, model, size, seed]
  permission: auto
```

### Registered tools in the MVP

| Tool | What it does | Lane | Runs on | Leaves the machine |
|---|---|---|---|---|
| `plan.concepts`, `plan.details` | Write the ContentPlan in two steps | llm | Model Gateway → Ollama | Nothing, unless the brand is `hosted_all` and a hosted LLM is enabled |
| `plan.repair` | Fix a plan from the validator's error list | llm | Model Gateway → Ollama | As above |
| `text.captions` | Platform captions and hashtags | llm | Model Gateway → Ollama | As above |
| `text.shorten` | Shorten one line that does not fit its slot or time | llm | Model Gateway → Ollama | As above |
| `image.background` | Background picture, no text | net or cpu | Image Provider Router | Image prompt only |
| `image.compose` | Crop, optional cutout, place on the template, render PNG | light | Image Processor + Template Renderer | Nothing |
| `reel.scene_visuals` | Four scene pictures | net or cpu | Image Provider Router | Image prompts only |
| `reel.voice` | One WAV per sentence | light | Model Gateway → Piper | Nothing |
| `reel.timing` | Scene lengths that add up to 600 frames | light | Python | Nothing |
| `reel.subtitles` | SRT file and subtitle cards | light | Subtitle Builder + Template Renderer | Nothing |
| `reel.audio_mix` | Voice plus ducked music, loudness | cpu | FFmpeg | Nothing |
| `reel.scene_motion`, `reel.compose` | Scene clips, then the final MP4 | cpu | FFmpeg | Nothing |
| `qc.text`, `qc.image`, `qc.reel` | Automated checks | light | QC Engine | Nothing |

**Deliberately not registered**, so no plan, model or bug can trigger them: posting to social media, sending email or messages, deleting library items, running shell commands, opening arbitrary websites, and paying for anything outside a brand's opt-in adapters.

## 2 · Models: Model Registry and Model Gateway

### Models by role

| Role | Default | Runs | License | Fallback | Notes |
|---|---|---|---|---|---|
| Planner and writer, English and Bangla | Qwen3 4B, 4-bit, in Ollama | Local CPU | Apache-2.0 | Retries, then the manual plan form; a hosted LLM only under `hosted_all` | 3–4 GB RAM; about 6–10 tokens per second (estimate); thinking mode off |
| English-only alternative | Llama 3.2 3B | Local CPU | Llama 3.2 Community License | — | No official Bangla support |
| Background images, first choice | FLUX.1 schnell on Cloudflare Workers AI | Hosted | Apache-2.0 | Next adapter | About 57.6 neurons for one 1024 × 1024 image at 4 steps |
| Background images, second choice | A model on Hugging Face Inference Providers | Hosted | Depends on the model | Next adapter | Small monthly credit on a free account |
| Background images, offline | SD 1.5 + LCM in ComfyUI CPU mode or FastSD CPU | Local CPU | CreativeML OpenRAIL-M | Template background | 30–90 s per image (estimate); never runs while Ollama has a model loaded |
| Voice | Piper `bn_BD` voice and an English Piper voice | Local CPU | Engine GPL-3.0 (piper1-gpl); each voice has its own license | Another voice, an uploaded recording, then a reel without voice | `bn_BD` voice license still to be confirmed on its official card |
| Speech recognition, optional | faster-whisper with the Whisper small model | Local CPU | MIT | Check skipped | Used only to check English voiceover against the script |
| Embeddings, later and optional | A small multilingual embedding model, chosen when needed | Local CPU | To be checked | Recency and tag selection | Only worth adding when a brand has hundreds of approved examples |

The list lives in `config/models.yaml`. The Management Console can change the model for a role; a job records which model it used.

### What the Model Gateway does

Every model call, local or hosted, goes through the Model Gateway. It:

- **Maps a role to a model**, so code asks for "planner" or "voice_bn", never a model name.
- **Pins the exact version**: the Ollama model digest or the provider's model id. The version is written to the trace and to the asset's provenance, so a result can be explained later.
- **Applies per-role settings**: temperature (about 0.4 for planning), 8k context, a maximum output length, the JSON schema in Ollama's `format` field, and `think: false`.
- **Manages memory**: before a heavy `cpu` task, it asks Ollama to unload the model if free RAM is below the threshold set in the memory budget.
- **Checks health** when the worker starts and before each `llm` task, with a timeout per role.
- **Measures** tokens in, tokens out, prompt time and generation time from Ollama's response. These numbers drive the context budget and the time estimates in the Studio.
- **Gates hosted models**: a hosted LLM or hosted voice is refused unless the brand's data policy is `hosted_all` and an admin has enabled that adapter.

## 3 · Context management

On this laptop, context costs time more than memory. The model reads the whole prompt before it writes a word, and on a 4-core CPU a long prompt can take a minute or more to read (estimate; Phase 0 measures it). Small, focused prompts are faster. With a 4B model they also tend to give better answers.

```mermaid
flowchart TB
    %% How the Context Manager assembles one LLM prompt within its token budget. Explained in docs/architecture/agent-core.md
    subgraph KEEP["Always kept"]
        sys["System prompt + JSON schema<br/>versioned · about 500 tokens"]
        brief["Brief core fields + locked text<br/>about 300 tokens"]
        rules["Brand rules: banned words,<br/>claims, required lines · about 150"]
        task["Task slice: chosen concept,<br/>this deliverable only · about 300"]
    end

    subgraph TRIM["Trimmed when over budget"]
        ex["1st · 2–3 approved examples<br/>about 350 tokens"]
        fb["2nd · reviewer feedback notes<br/>about 100 tokens"]
        voice["3rd · brand voice detail<br/>about 300 → one line"]
    end

    count{"Count tokens<br/>Qwen3 tokenizer<br/>2,500 or fewer?"}
    cut["Trim the next part<br/>1st, then 2nd, then 3rd"]
    send["Model Gateway<br/>Ollama · 8k context"]
    save[("prompt.json saved with the task<br/>hash · template version · token counts")]

    sys ~~~ brief ~~~ rules ~~~ task
    ex ~~~ fb ~~~ voice
    KEEP --> count
    TRIM --> count
    count -- "no" --> cut
    cut --> count
    count -- "yes" --> send
    send --> save

    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef store fill:#ECEFF1,stroke:#455A64,color:#263238
    classDef warn fill:#FFF8E1,stroke:#F9A825,color:#5D4037

    class sys,brief,rules,task,count be
    class ex,fb,voice,cut warn
    class send ailocal
    class save store
    style KEEP fill:#FAF8FF,stroke:#5E35B1
    style TRIM fill:#FFFDF5,stroke:#F9A825
```

### The budget for one call

| Part | Kept? | Budget (English, estimate) | Comes from |
|---|---|---|---|
| System prompt and output schema | Always | About 500 tokens | Versioned prompt template for the role |
| Brief core fields and locked text | Always | About 300 | CampaignBrief |
| Brand rules: banned words, claims policy, required lines | Always | About 150 | LLM pack from the Brand Context Builder |
| Task slice: the chosen concept and only this deliverable's spec | Always | About 300 | Working memory of the job |
| Approved examples, 2–3 | Trimmed first | About 350 | LLM pack |
| Reviewer feedback notes, up to 3 | Trimmed second | About 100 | Feedback memory |
| Brand voice detail | Cut to one line last | About 300 | LLM pack |
| **Total** | | **About 2,000, hard limit 2,500** | |

The answer gets up to about 1,200 tokens. Everything fits easily in the 8k context; the budget is there for speed.

**Bangla costs more tokens.** Bangla text usually needs more tokens than English for the same meaning, so a Bangla brief uses more of the budget. Tokens are counted locally with the Qwen3 tokenizer file (Hugging Face `tokenizers` library). Phase 0 measures the ratio and sets a budget per language. If the tokenizer file is missing, a conservative estimate is used instead.

### Memory

| Memory | What it holds | Where | Lifetime | Enters a prompt as |
|---|---|---|---|---|
| Working memory | The plan, task outputs and decisions for one job | SQLite and `jobs/{job_id}/` | The job (files are cleaned after about 14 days; records stay) | The task slice |
| Brand memory | Profile, rules, approved examples | BRAND, library | Until changed; frozen per job by the brand snapshot | The LLM pack |
| Feedback memory | Short notes from reviewers: a "before → after" pair or a rule such as "avoid the word 'সেরা'" | FEEDBACK_NOTE | Until an admin removes it | Feedback notes |
| System memory | Measured speeds, provider health, usage | PROVIDER_CALL, SETTING | Rolling | Never; used for scheduling and estimates |

A feedback note is created only when a reviewer edits text and ticks **"remember this"**. One-off edits therefore do not turn into rules by accident.

### Rules

1. **Every call is stateless.** No chat transcript is carried from one call to the next. What a call needs is in the job's working memory and is passed in explicitly.
2. **Stable parts go first**: the system prompt, schema and brand rules. The engine can then reuse the start of the prompt where it supports prefix caching. Phase 0 checks whether Ollama does this on this machine.
3. **Uploaded documents and pasted web text are data, not instructions.** They go inside a marked data block. Because the model cannot call tools, injected text can at worst produce bad copy, which the plan checks and human review catch.
4. **Repair prompts are short**: the schema, the exact errors and the faulty output. The examples are dropped.
5. **Every prompt is saved** as `jobs/{job_id}/tasks/{task_id}/prompt.json`, with its hash, template version and token counts. Any output can be explained and reproduced.

## 4 · Guardrails

The Guardrail Engine runs the checks at five checkpoints and records each decision. Checkpoint 2 is the existing plan validation from [complete-content-workflow.md](../workflows/complete-content-workflow.md), with two new rules. Checkpoint 4 is the QC Engine from [quality-control-workflow.md](../workflows/quality-control-workflow.md).

```mermaid
flowchart TB
    %% Guardrail checkpoints from brief to approval. Explained in docs/architecture/agent-core.md
    input["Brief and uploads"]
    g1["1 · Input check<br/>API Server"]
    plan["LLM answer"]
    g2["2 · Plan check<br/>every LLM answer"]
    g3["3 · Tool check<br/>every tool call"]
    run["Tool runs"]
    g4["4 · Output check<br/>QC Engine"]
    g5["5 · Human review<br/>Content Studio"]
    lib[("Asset Library")]

    r1["Rejected with<br/>field messages"]
    r2["Repair, max 2<br/>then manual form"]
    r3["Refused: next<br/>adapter or fallback"]
    r4["Regenerate, max 2<br/>then flagged"]

    input --> g1
    g1 -- "pass" --> plan
    g1 -- "fail" --> r1
    plan --> g2
    g2 -- "pass" --> g3
    g2 -- "fail" --> r2
    g3 -- "allowed" --> run
    g3 -- "refused" --> r3
    run --> g4
    g4 -- "pass or warn" --> g5
    g4 -- "block" --> r4
    g5 -- "approve" --> lib

    classDef fe fill:#E3F2FD,stroke:#1565C0,color:#0D47A1
    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef store fill:#ECEFF1,stroke:#455A64,color:#263238
    classDef human fill:#FCE4EC,stroke:#AD1457,color:#880E4F
    classDef fail fill:#FFEBEE,stroke:#C62828,color:#B71C1C

    class input fe
    class g1,g2,g3 be
    class plan ailocal
    class run,g4 proc
    class g5 human
    class lib store
    class r1,r2,r3,r4 fail
```

| # | Checkpoint | Where it runs | What it checks | On failure |
|---|---|---|---|---|
| 1 | Input | API Server, on every brief and upload | Brief schema and required fields per deliverable; file type, size and dimensions; locked text format; logo and font present for visual deliverables; brief language | Rejected with field-level messages; nothing is queued |
| 2 | Plan | Job Worker, after every LLM answer | Schema, locked text, lengths, Bengali-script share, banned words, image prompts without brand names or prices. **New: no new facts.** Every number, price, date, percentage, phone number and web address in the copy must appear in the brief or brand profile. **New: claims policy.** Words such as "guaranteed", "100%", "best", "১০০%", "গ্যারান্টি" or "সেরা" are blocked unless the brand's claims list allows them | Repair prompt with the exact errors (at most two), then the manual plan form |
| 3 | Tool | Job Worker with the Tool Registry, before every tool call | Tool registered and enabled; input matches its schema; brand data policy allows what the tool sends out; quota guard (stop at 90% of a free allocation) and paid spend cap (0 by default); enough RAM and disk; file paths inside `data/`; child processes started with argument lists, never shell strings | The call is refused; the next adapter or the tool's fallback is used; logged |
| 4 | Output | QC Engine, after each deliverable is made | The check catalog: file integrity, sizes, 20.0 s duration, audio, logo, text overflow, platform limits and more | Automatic regeneration of the failed part (at most two), then flagged for review |
| 5 | Human | Content Studio review | Every deliverable needs approval. Overriding a blocking result needs a written reason | — |

**Outcomes.** Each check ends in one of four results: *pass*, *block* (stop with a reason), *repair* (fix automatically, within limits) or *warn* (show the evidence in review). Every result other than pass is stored as a GUARDRAIL_EVENT with the checkpoint, rule, evidence and, for overrides, who and why.

**Fail closed.** If a blocking check itself crashes, the result counts as *block*, not *pass*. A crashing warning check counts as *warn*.

**Per-brand settings**, kept in the brand profile's rules: banned words in English and Bangla, allowed claims with an evidence note, required lines such as a disclaimer, topics that need a second reviewer, and the data policy. For a university, for example, "100% job placement", "guaranteed admission", rankings and accreditation claims are blocked unless the profile holds an evidence note for them.

**Baseline security**, part of checkpoint 3 and the management system:

- The Content Studio and API Server listen on `127.0.0.1` only.
- Hosted-provider API keys are kept in Windows Credential Manager through the Python `keyring` library, never in the repository or the database.
- Logs and traces redact keys.

**What guardrails cannot do.** They cannot judge Bangla tone. They cannot catch a factual error that matches a wrong brief, or an invented claim without a number in it, such as "the most loved campus". They cannot spot every flaw in an AI image. That is why human review stays mandatory.

## 5 · Management system

The management system is the control plane: the place where a person sees and controls what the harness does. It is a **Management** area inside the Content Studio, backed by the API Server, configuration files and SQLite. It is not on the generation path. If it is unavailable, jobs keep running with the current settings.

| Screen | Shows | Controls |
|---|---|---|
| Jobs and queue | Running, waiting and failed tasks per lane, with reasons | Cancel, retry, raise priority, pause the queue |
| Tools | Every registered tool, its adapters, health and circuit-breaker state | Enable or disable a tool or adapter, change adapter order, set limits |
| Models | The model for each role, installed versions, measured speed, RAM, license note | Choose the model for a role, unload a model |
| Guardrails | Global and per-brand rules, recent blocks and overrides, feedback notes | Edit banned words and claims lists, remove feedback notes |
| Usage and cost | Cloudflare neurons today, Hugging Face credit used, paid spend (0 by default), images per provider | Daily caps per provider, paid spend cap per brand |
| Traces | For any job: each task's tool, adapter, model and version, prompt version, tokens, time and guardrail events | Open the saved prompt and output |
| Prompts | Versioned prompt templates per role | Switch versions after the evaluation set passes |
| System | CPU, RAM, disk, engine status, backups, cleanup | Run a backup, clean old job folders |

**Settings.** Defaults live in versioned files: `config/tools.yaml`, `config/models.yaml`, `config/guardrails.yaml`, `config/recipes/` and `config/platform_limits.yaml`. A change made in the console is stored in the SETTING table with who made it, when, and the old and new values. Each job records the settings version it ran with, next to its brand snapshot.

**Evaluation set.** A fixed set of 10–20 sample briefs in English and Bangla, across several brands, with the properties each result must have. It is run before switching a model or prompt version. The results compared are the valid-plan rate, guardrail blocks and time per plan. It starts as a command-line script in Phase 2; the console gets a button for it later.

**Users and roles.** The MVP has one local user with no login, protected by listening on localhost only. Accounts with roles come with the Phase 6 upgrades: **Admin** (tools, models, rules, caps), **Creator** (briefs and edits) and **Reviewer** (approve and reject).

## Component catalog

The same nine questions as in [component-interaction.md](component-interaction.md).

### Tool Registry

| | |
|---|---|
| What it does | Holds every tool the harness may run, with schemas, lane, timeout, retry policy, adapters, data policy, cost unit, cache key and permission. Validates recipes. |
| Why it is needed | One list of allowed actions makes the harness safe to extend: a new provider is a new adapter entry, not new pipeline code. Unregistered actions cannot happen. |
| Input | Tool definitions in code, `config/tools.yaml`, console overrides from SETTING. |
| Output | Resolved tool specs for the Orchestrator and Job Worker; the tool list for the console. |
| Talks to | Orchestrator, Job Worker, Guardrail Engine, API Server (for the console). |
| Runs | Locally, as a backend module. |
| Hardware | Negligible. |
| Fallback | Invalid configuration stops the worker from starting, with a clear message. The API Server and Studio keep working. |
| Cost | Free. |

### Model Gateway

| | |
|---|---|
| What it does | Sends every model call to the model assigned to its role, with pinned versions and per-role settings. Loads and unloads models, checks health and measures speed. |
| Why it is needed | Swapping a model becomes a configuration change. Every result can be traced to an exact model version. Memory use is coordinated with the lanes. |
| Input | Role, prompt from the Context Manager (or text for voice), `config/models.yaml`, brand data policy. |
| Output | Model responses, token counts and timings. |
| Talks to | Job Worker, Context Manager, Ollama, Piper, optional hosted adapters. |
| Runs | Locally, as a backend module. |
| Hardware | Negligible itself; it controls the 3–4 GB that Ollama uses. |
| Fallback | A missing model or failed health check makes `llm` tasks wait with the reason shown, including the command to install the model. |
| Cost | Free. |

### Context Manager

| | |
|---|---|
| What it does | Builds each LLM prompt from the role template, brief, task slice, brand pack, examples and feedback notes. Counts tokens and trims to the budget. Saves the prompt with the task. |
| Why it is needed | Prompt length sets planning time on this CPU and affects a small model's quality. Saved prompts make results reproducible. |
| Input | Prompt templates, CampaignBrief, ContentPlan fragment, BrandContextPack, FEEDBACK_NOTE rows. |
| Output | A prompt within budget, and `prompt.json`. |
| Talks to | Job Worker, Model Gateway, SQLite, File Store. |
| Runs | Locally, as a backend module. |
| Hardware | Negligible. The Qwen3 tokenizer file is a few megabytes. |
| Fallback | Uses a conservative estimate if the tokenizer file is missing. If the always-kept parts alone exceed the budget, the task fails as "brief too long", with the counts. |
| Cost | Free. |

### Guardrail Engine

| | |
|---|---|
| What it does | Runs the checks at the input, plan, tool and output checkpoints, applies global and per-brand rules, and records every decision. |
| Why it is needed | It keeps a small model, free providers and automation inside clear limits, and leaves a record of what was stopped and why. |
| Input | Briefs, LLM answers, tool calls with their specs, finished files, rules from `config/guardrails.yaml` and the brand snapshot. |
| Output | Pass, block, repair or warn, with evidence; GUARDRAIL_EVENT rows. |
| Talks to | API Server, Job Worker, Tool Registry, QC Engine, SQLite. |
| Runs | Locally, as a backend module. |
| Hardware | Light: text checks are fast. Output checks are the QC Engine's own cost. |
| Fallback | Fails closed for blocking checks and fails to *warn* for warning checks. |
| Cost | Free. |

### Management Console

| | |
|---|---|
| What it does | The Management area of the Content Studio: jobs and queue, tools, models, guardrails, usage and cost, traces, prompts, system. |
| Why it is needed | People need to see what the agent did, control what it may do and spend, and change models or rules without editing code. |
| Input | Admin actions; status, usage and traces from the API Server. |
| Output | Settings changes, stored in SETTING with an audit record. |
| Talks to | API Server only, like the rest of the Studio. |
| Runs | Locally, in the user's browser, as part of the Content Studio. |
| Hardware | Negligible. |
| Fallback | Not on the generation path. If it is down, jobs run with the current settings. |
| Cost | Free. |

## Data model additions

| Table | Holds | Notes |
|---|---|---|
| GUARDRAIL_EVENT | Job, task or deliverable; checkpoint; rule; result (block, repair, warn, override); evidence; who and why for overrides | Passing checks are not stored, to keep the table small |
| FEEDBACK_NOTE | Brand, language, platform, kind (rule or example), text, the review event it came from, active flag | Created only when a reviewer ticks "remember this" |
| SETTING | Key, value, previous value, who, when | Console overrides of the configuration files |
| PROVIDER_CALL (extended) | Adds model version, prompt template version, tokens in, tokens out and a link to the saved prompt | Now logs local engine calls too, so it serves as the trace |

The updated diagram is in [high-level-architecture.md](high-level-architecture.md).

## Inputs and outputs

| Part | Receives | Produces |
|---|---|---|
| Tool Registry | Tool code, configuration, console settings | Resolved tool specs, validated recipes |
| Model Gateway | Role and prompt | Model answer, version, token counts, timings |
| Context Manager | Brief, plan fragment, brand pack, examples, feedback | Prompt within budget, saved `prompt.json` |
| Guardrail Engine | Briefs, answers, tool calls, files, rules | Decisions and GUARDRAIL_EVENT rows |
| Management Console | Admin actions, system state | Settings with an audit record |

## Component responsibilities

- **The Tool Registry decides what can be done.** Recipes and tasks may only name registered, enabled tools.
- **The Model Gateway decides which model answers.** No other code names a model or calls an engine directly.
- **The Context Manager decides what the model is told.** No other code assembles prompts.
- **The Guardrail Engine decides whether a step may proceed.** It runs before and after work, never instead of human review.
- **The Management Console decides nothing on its own.** It shows state and records human choices.

## Error and fallback handling

| Failure | What happens |
|---|---|
| Invalid tool configuration (bad YAML, recipe names an unknown tool) | The worker refuses to start and says which line is wrong. The Studio and API keep working. |
| A tool is disabled in the middle of a job | Its waiting tasks pause with the reason "disabled". An admin re-enables it, or the tool's fallback adapter is used where one exists. |
| A model is missing or has a different digest | The gateway health check fails. `llm` tasks wait, and the console shows the model name and the command to install it. |
| The prompt is over budget even after trimming | The task fails as "brief too long", with the counts, so the user can shorten the brief. |
| A guardrail check crashes | Blocking checks fail closed; warning checks become warnings. The error is logged. |
| The Management Console is down | Generation continues with the current settings. |
| The tokenizer file is missing | A conservative estimate replaces exact counts. |

## Limitations

- A 4B model choosing a repair action can still choose badly. Attempt limits and human review contain the damage.
- The "no new facts" rule matches patterns: numbers, dates, prices, phone numbers, web addresses. It cannot catch an invented claim that has no number in it. The claims list narrows the gap; human review closes it.
- Feedback notes accumulate. An admin should prune them now and then, or old preferences will crowd out examples.
- All token budgets and times here are estimates until Phase 0 measures them on the laptop.
