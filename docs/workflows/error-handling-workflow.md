# Error handling workflow

> AI Content Generation Harness · architecture blueprint · draft 0.1 · reviewed 22 December 2026

## Purpose

This document defines how background work is queued, run, retried, switched to fallbacks, cancelled and protected against duplicates. It also gives the system's behaviour for each failure the brief asks about: Ollama unavailable, image provider failure, video rendering failure, voice failure, user cancellation and double submission.

## Task lifecycle

```mermaid
stateDiagram-v2
    %% Lifecycle of one background task. Explained in docs/workflows/error-handling-workflow.md
    [*] --> Waiting : task created
    Waiting --> Queued : dependencies done
    Queued --> Running : worker claims lease
    Queued --> Cancelled : user cancels
    Running --> Succeeded : output saved and verified
    Running --> RetryWait : transient error, attempts left
    RetryWait --> Queued : backoff elapsed
    Running --> Queued : lease expired, worker lost
    Running --> Failed : permanent error or no fallback left
    Running --> Cancelling : user cancels
    Cancelling --> Cancelled : process stopped, temp files removed
    Failed --> Queued : manual retry from Studio
    Succeeded --> [*]
    Cancelled --> [*]
    Failed --> [*]

    note right of Running
        Tries providers in fallback order
        Renews its lease every 15 s
        Checks the cancel flag between steps
    end note
```

| State | Meaning |
|---|---|
| Waiting | Created, but some tasks it depends on have not finished |
| Queued | Ready to run; waiting for a free lane |
| Running | Claimed by the worker with a lease; the lease is renewed every 15 s |
| RetryWait | Failed with a temporary error; will return to Queued after a backoff delay |
| Succeeded | Outputs written and verified |
| Failed | Permanent error, or retries and fallbacks used up; the reason is shown in the Studio |
| Cancelling | Cancel requested while running; the worker is stopping the work |
| Cancelled | Stopped by the user; temporary files removed |

If a task stays Running past its lease (60 s without a heartbeat), the worker is presumed lost and the task returns to Queued with its attempt count kept. Cancelling a job moves every Waiting and Queued task straight to Cancelled.

## Worker loop

```mermaid
flowchart TD
    %% Background job processing and error handling loop. Explained in docs/workflows/error-handling-workflow.md
    poll["Worker loop<br/>every 1 to 2 s"]
    claim{"Claimable task?<br/>queued · lane free · RAM ok"}
    lease["Claim with lease<br/>one atomic UPDATE"]
    run["Run task handler<br/>heartbeat every 15 s"]
    cancel{"Cancel<br/>requested?"}
    res{"Result"}
    ok["Write outputs atomically<br/>status succeeded"]
    next["Release dependent tasks"]
    kind{"Error kind"}
    att{"Attempts<br/>left?"}
    backoff["status retry_wait<br/>backoff 30 s · 2 min · 10 min"]
    fb{"Fallback<br/>available?"}
    usefb["Switch to next provider<br/>or simplified mode"]
    fail["status failed<br/>reason shown in Studio"]
    stop["Stop subprocess<br/>delete temp files<br/>status cancelled"]

    poll --> claim
    claim -- "no" --> poll
    claim -- "yes" --> lease
    lease --> run
    run --> cancel
    cancel -- "yes" --> stop
    stop --> poll
    cancel -- "no" --> res
    res -- "success" --> ok
    ok --> next
    next --> poll
    res -- "error" --> kind
    kind -- "transient: timeout, 5xx" --> att
    kind -- "quota or rate limit" --> fb
    kind -- "permanent: bad input, bug" --> fail
    att -- "yes" --> backoff
    backoff --> poll
    att -- "no" --> fb
    fb -- "yes" --> usefb
    usefb --> run
    fb -- "no" --> fail
    fail --> poll

    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef fail fill:#FFEBEE,stroke:#C62828,color:#B71C1C

    class poll,claim,lease,run,cancel,res,next be
    class ok proc
    class kind,att,backoff,fb,usefb,fail,stop fail
```

**Claiming** is a single atomic statement: set a task to Running with a lease where it is still Queued, its lane has room, and enough RAM is free. Only one worker can ever win a task, even if a second worker is started later.

**Lanes** cap concurrency on the 4-core laptop. `llm` allows 1 task. `cpu` allows 1 task, and by default not alongside `llm`. `net` allows 2 and `light` allows 2. Before a `cpu` task that runs local image generation, the worker asks Ollama to unload its model.

**Outputs** are written under a temporary name and renamed when complete. A task that is re-run simply overwrites its own outputs, so every handler is safe to retry.

## Retry policy

| Error kind | Examples | Retries on the same provider | Backoff | After that |
|---|---|---|---|---|
| Transient | Timeout, connection reset, HTTP 5xx, Ollama restarting | Up to 3 | 30 s, 2 min, 10 min, with random jitter | Fallback, if any |
| Quota or rate limit | HTTP 429, "daily limit reached" | 0 | — | Next provider at once; this provider is skipped until its reset time |
| Invalid model output | JSON fails the schema; rule violations | 2 repair prompts | None | Fallback plan form |
| Content refusal | Provider safety filter rejects the prompt | 1, with a rewritten prompt | None | Next provider, then template background |
| Resource | Out of memory, process killed, disk nearly full | 1, after cleanup or once other heavy tasks finish | 2 min | Simplified mode, or pause the queue |
| Permanent | Missing input file, bad configuration, model not installed, FFmpeg filter syntax error | 0 | — | Failed, with the error and a suggested fix |

A **circuit breaker** per provider opens after 3 consecutive failures and skips that provider for 10 minutes. This avoids wasting time and quota on a service that is down.

## Fallback chains

| Capability | Chain, in order |
|---|---|
| Content plan | Ollama (Qwen3 4B) → repair prompts → (opt-in) hosted LLM → manual plan form prefilled with template copy |
| Scene and post images | Cloudflare Workers AI → Hugging Face Inference Providers → Local CPU Generator (if enabled) → template background (or product photo) |
| Voiceover | Chosen voice → other allowed voice or engine → uploaded recording → no voiceover (on-screen text + music) |
| Subtitles | Burned-in cue cards → SRT file delivered separately |
| Music | Licensed track by mood → any licensed track of the right length → no music |
| Reel render | Full render → retry → simplified mode (static scenes, crossfades) → failed with log |

Every fallback taken is recorded on the deliverable and shown in review, for example "Image: template background (Cloudflare quota used)". A fallback is never silent.

## Idempotency and duplicate submissions

1. **Same click twice**: the Studio creates one `Idempotency-Key` per form submission and sends it with `POST /campaigns/{id}/jobs`. The JOB table has a unique index on that key. A second request with the same key returns the existing job (HTTP 200, same `job_id`) instead of creating another.
2. **Same brief submitted again on purpose or by mistake**: the API computes a fingerprint from the brand, the normalized brief, the brand profile version and the deliverable list. If a job with the same fingerprint is queued or running, the Studio asks: "A matching job is already running. Open it, or start another anyway?"
3. **Same expensive work requested twice**: image and voice outputs are cached by content hash, so a duplicate job reuses finished images and audio instead of spending quota again.
4. **Same task run twice** (after a lost lease): handlers are idempotent and outputs are renamed atomically. The second run replaces the first without corrupting anything.

## Cancellation

1. The user presses **Cancel** on a job or a single deliverable. The API sets `cancel_requested` and returns at once.
2. Waiting and Queued tasks of that job become Cancelled in one statement.
3. The running task's handler checks the flag between steps and at each heartbeat. Its subprocess runner checks it every second while waiting on FFmpeg, Piper, the Template Renderer or a local generator. On cancel it stops the whole process tree (on Windows, child processes are stopped too) and moves the task to Cancelling, then Cancelled.
4. Hosted HTTP requests are aborted locally. The provider may still finish the request and count it against the quota.
5. Ollama requests are aborted by closing the connection, which normally stops generation; Phase 0 confirms this.
6. Temporary files are deleted. **Finished deliverables are kept**: the user can still review or discard them.
7. The Studio shows the job as Cancelled, with which deliverables finished.

## Required failure scenarios

### Ollama is unavailable

| | |
|---|---|
| Detection | `GET /api/version` health check before planning; connection refused or timeout on a call; "model not found" error |
| System behaviour | Planning tasks go to RetryWait (30 s, 2 min, 10 min). Tasks that do not need the LLM keep running, for example regenerating a background for an existing plan. "Model not found" is permanent, with the fix shown (`ollama pull qwen3:4b`). |
| User sees | A banner: "Text engine offline: start Ollama". The job shows "waiting for text engine". |
| Recovery | Resumes automatically when Ollama answers. After the retries, the user can choose **Write copy manually**: the plan form opens prefilled from templates and the pipelines continue from it. A hosted LLM is used only if the brand's data policy allows it and one is configured. |

### The image-generation provider fails

| | |
|---|---|
| Detection | Timeout, 5xx, 429 or quota message, safety refusal, corrupt or blank image |
| System behaviour | Retry rules above, then the next provider in the chain. The circuit breaker opens after 3 consecutive failures. Ends at a template background, which cannot fail. |
| User sees | Progress continues; the deliverable notes which source was used. The Studio's usage panel shows provider quotas. |
| Recovery | Later, the user can press **Regenerate background** once quota resets, keeping all text and layout. |

### Video rendering fails

| | |
|---|---|
| Detection | Non-zero FFmpeg exit code, its error output, a missing output file, or failed validation (duration, size, decode) |
| System behaviour | Errors are classified from FFmpeg's output. A missing input re-runs the upstream task. Out-of-memory or a killed process is retried once, after other heavy tasks finish. A filter graph error is permanent, because it is a bug: the task fails at once, with the full log saved. On the second render failure, **simplified mode** is used: static scenes, crossfades, fewer overlays. |
| User sees | "Rendering failed, retrying in simplified mode", or a failure with a short reason and a link to the log |
| Recovery | **Retry render** reuses all finished visuals, voice and subtitles; only the composition re-runs. |

### Voice generation fails

| | |
|---|---|
| Detection | Piper exits with an error, writes an empty or zero-length WAV, or the voice model file is missing |
| System behaviour | Retry once. Then the next voice option allowed by the data policy. Then the reel is built **without voiceover**: on-screen text and music, timed by the storyboard targets. |
| User sees | The reel arrives flagged "no voiceover: voice engine failed", with the reason |
| Recovery | **Regenerate voice** after fixing the cause, or upload a recorded voiceover, which is timed with faster-whisper |

### The user cancels a generation task

See "Cancellation" above. Running external processes are stopped, temporary files deleted, finished deliverables kept, and the job marked Cancelled. Quota already consumed by hosted calls in flight cannot be refunded.

### A generation request is submitted twice

See "Idempotency and duplicate submissions" above. A double click creates one job. A deliberate resubmission prompts the user. Duplicate work reuses cached outputs.

## Other failures worth planning for

| Failure | Handling |
|---|---|
| Worker process crashes or the laptop restarts | Leases expire; tasks return to the queue and resume. The start script restarts the worker. |
| RAM below the threshold before a heavy task | The task stays Queued until RAM is free; the Studio shows "waiting for memory" |
| Disk below the free-space threshold (for example 5 GB) | Heavy tasks pause and old job folders are cleaned up; if still low, the queue pauses with a visible message |
| Hosted provider changes its terms, model or API | The adapter fails its health check and the circuit breaker opens. The chain continues, and an admin notice asks for a review. |
| Corrupted file found later | The hash in ASSET fails to match; the file is marked bad and can be regenerated |
| Database locked | Busy timeout, then retry; transactions are kept short |
| Network offline | Hosted providers are skipped immediately; everything local continues |

## Observability

- **Job timeline** in the Studio: every task with start, end, attempts, lane, provider and fallback used.
- **Logs**: one structured log line per task step, plus full FFmpeg, Piper and renderer output saved with the task.
- **PROVIDER_CALL** table: per-provider success rate, latency and units used per day. It feeds the usage panel and the quota guard.
- **Health endpoint**: `GET /system/health` reports Ollama status, the installed model, Edge availability, the FFmpeg version, free RAM, free disk and provider breakers.

## Inputs and outputs

| Input | Output |
|---|---|
| Tasks and their results; cancel requests; health checks | State transitions, retries, fallbacks taken, user-visible reasons, logs |

## Component responsibilities

| Component | Responsibility |
|---|---|
| Job Worker | Leases, heartbeats, retries, backoff, fallbacks, cancellation, RAM and lane limits |
| Image Provider Router | Provider-level retries, circuit breakers, quota guard |
| Job Queue (SQLite) | Durable state and atomic claiming |
| API Server | Idempotency keys, fingerprint check, cancel endpoint, health endpoint |
| Content Studio | Shows status, reasons and recovery actions; never hides a fallback |
