# 20-second reel generation workflow

> AI Content Generation Harness · architecture blueprint · draft 0.1 · reviewed 22 December 2026

## Purpose

This document describes how the harness makes a vertical 1080 × 1920, 20-second MP4 for Instagram Reels, YouTube Shorts and TikTok on a laptop with integrated graphics. It covers the storyboard, scene timing, voiceover synchronization, subtitles, music, motion, transitions, brand elements, FFmpeg composition and validation.

The laptop cannot run AI video models, so reels are **motion graphics built from still images**. Each scene is a picture with slow camera movement, text, voice and music, joined by crossfades. This is a common format for short promotional video, and it renders in minutes on a CPU.

## The pipeline

```mermaid
flowchart TD
    %% 20-second reel generation workflow, steps 1 to 12. Explained in docs/workflows/reel-generation-workflow.md
    script["1 · Receive campaign script<br/>from ContentPlan"]
    board["2 · Storyboard<br/>target duration per scene"]
    split["3 · Split into four scenes<br/>hook · product · benefits · CTA"]
    assets["4 · Scene visuals<br/>image pipeline or uploads"]
    vo["5 · Voiceover per scene<br/>Piper TTS to WAV"]
    timing["Timing plan<br/>fit scenes to 20 s around<br/>measured voice lengths"]
    subs["6 · Subtitles<br/>one cue per phrase, voice-timed"]
    lib[("Music Library<br/>licensed tracks")]
    mix["7 · Audio mix<br/>voice + music, ducked, normalized"]
    motion["8 · Motion + transitions<br/>slow zoom or pan · 0.4 s crossfades"]
    brand["9 · Brand layer<br/>logo · colors · CTA end card"]
    mux["10 · FFmpeg composition<br/>video + audio + subtitles"]
    val{"11 · Validate<br/>20 s ± 0.1 · 1080×1920 · audio"}
    out[("12 · Final MP4<br/>H.264 + AAC")]
    fixr["Fix timing or shorten script<br/>re-render once, validate again"]

    script --> board
    board --> split
    split --> assets
    split --> vo
    vo -- "measured durations" --> timing
    assets --> motion
    timing --> motion
    timing --> subs
    timing --> mix
    lib --> mix
    motion --> brand
    brand --> mux
    subs --> mux
    mix --> mux
    mux --> val
    val -- "pass" --> out
    val -- "fail" --> fixr

    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef store fill:#ECEFF1,stroke:#455A64,color:#263238
    classDef fail fill:#FFEBEE,stroke:#C62828,color:#B71C1C

    class script,board,split,timing be
    class vo ailocal
    class assets,motion,brand,subs,mix,mux,val proc
    class lib,out store
    class fixr fail
```

## Example storyboard

```mermaid
gantt
    %% Example 20-second storyboard. Explained in docs/workflows/reel-generation-workflow.md
    title Example 20-second reel timeline
    dateFormat ss
    axisFormat %S s
    section Scenes
    1 Hook                 :s1, 00, 4s
    2 Product showcase     :s2, after s1, 5s
    3 Benefits             :s3, after s2, 6s
    4 Call to action       :s4, after s3, 5s
    section Voice
    Hook line              :v1, 00, 3s
    Product line           :v2, 04, 4s
    Benefit lines          :v3, 09, 5s
    CTA line               :v4, 15, 4s
    section Overlay
    Logo bug               :l1, 00, 15s
    End card with logo     :l2, 15, 5s
    section Music
    Music bed, ducked      :m1, 00, 20s
```

| Scene | Final timeline | Purpose | Visual | Voice (example budget, English) | On-screen text |
|---|---|---|---|---|---|
| 1 · Hook | 0–4 s | Stop the scroll | Strongest AI scene or product shot, fast zoom-in | up to 8 words | The hook, large |
| 2 · Product showcase | 4–9 s | Show what it is | Product photo or AI scene, slow pan | up to 10 words | Product or service name |
| 3 · Benefits | 9–15 s | Why it matters | One or two scenes, slow zoom | up to 12 words | Two or three short benefit lines |
| 4 · Call to action | 15–20 s | What to do now | Brand end card: logo, CTA, contact | up to 8 words | CTA + website or phone (locked text) |

The voice lanes in the chart are examples. The real times come from the measured voiceover (see "Timing and voiceover synchronization").

## The 12 steps

| # | Step | Component | Output |
|---|---|---|---|
| 1 | Receive the campaign script from the ContentPlan | Job Worker | Reel entry: scenes with role, target length, voice line, on-screen text, image prompt |
| 2 | Generate the storyboard | Job Worker (from the plan) | Target length per scene, transition type, motion type, music mood |
| 3 | Divide into four scenes | Orchestrator | Four scene task groups |
| 4 | Generate or retrieve visuals per scene | Image pipeline | One 1296 × 2304 image per scene (20% larger than the frame, to leave room for motion) |
| 5 | Generate the voiceover | Voice Engine (Piper TTS) | One WAV per sentence, joined per scene, with measured durations |
| 6 | Generate subtitles | Subtitle Builder + Template Renderer | `subtitles.srt` and one transparent PNG card per cue |
| 7 | Add background music | Music Library + Video Composer | Trimmed, faded, ducked music mixed under the voice |
| 8 | Apply motion and transitions | Video Composer | One clip per scene with zoom or pan, then 0.4 s crossfades |
| 9 | Add logo and brand elements | Template Renderer + Video Composer | Logo bug on scenes 1–3; end card on scene 4; brand colors in text cards |
| 10 | Combine everything | Video Composer (FFmpeg) | `reel_1080x1920.mp4` |
| 11 | Validate duration and dimensions | QC Engine | QC report |
| 12 | Export the final MP4 | File Store | Deliverable pending review |

## Timing and voiceover synchronization

The reel must be **exactly 20 seconds** (validated to ± 0.1 s), and no sentence may be cut off or run over a transition. The voice decides the timing; the pictures adapt.

**Budgets before generation.** The plan gives each scene a voice budget. For English this is in words, at about 2.5 words per second of speech. For Bangla it is in characters, using a characters-per-second rate measured for the chosen voice in Phase 0. Plan validation rejects lines over budget, so most reels fit first time.

**Fitting after voice generation:**

1. Synthesize each sentence separately and measure its exact length (from the WAV header).
2. For each scene, the **required window** = voice length + padding. Padding is 0.25 s before the voice, 0.25 s after it, plus half of each 0.4 s crossfade touching the scene. The CTA scene adds 1.0 s so the end card holds on screen.
3. Start from the storyboard targets, raising any scene whose required window is longer than its target.
4. If the total is above 20 s, take the extra time from scenes that have slack, in proportion to their slack. No scene goes below its required window.
5. If the total is below 20 s, give the remainder to the CTA end card.
6. Round every window to whole frames (1/30 s) so the frames add up to exactly 600.
7. If even the required windows add up to more than 20 s:
   - First, re-synthesize with Piper's speaking rate up to 8% faster (`length_scale` down to about 0.93).
   - If it still does not fit, ask the LLM to shorten the longest lines to a stated budget (at most 2 attempts).
   - If it still does not fit, stop and flag the deliverable, highlighting the long line in the editor.

**Worked example** (targets 4, 5, 6, 5 s; required windows 3.4, 4.5, 6.5, 4.45 s, because scene 3's voice ran long):

| | Scene 1 | Scene 2 | Scene 3 | Scene 4 | Total |
|---|---|---|---|---|---|
| Target | 4.0 | 5.0 | 6.0 | 5.0 | 20.0 |
| Required | 3.4 | 4.5 | 6.5 | 4.45 | 18.85 |
| Raise to required | 4.0 | 5.0 | 6.5 | 5.0 | 20.5 |
| Slack available | 0.6 | 0.5 | 0 | 0.55 | 1.65 |
| Take 0.5 s in proportion | −0.18 | −0.15 | 0 | −0.17 | |
| Final, rounded to frames | 3.833 (115 f) | 4.833 (145 f) | 6.500 (195 f) | 4.833 (145 f) | 20.000 (600 f) |

**Placing the audio.** Voice for scene *i* starts 0.25 s after the midpoint of the transition into that scene. Crossfade *k* starts half a crossfade before boundary *k*, so FFmpeg's `xfade` offset for transition *k* is (sum of windows 1..k) − 0.2 s. Rendered scene clips include their crossfade halves. Their lengths are the window plus 0.2 s per neighbouring transition, which adds up to 20 + 3 × 0.4 = 21.2 s of clips for 20.0 s of output.

## Subtitles

- **Cues** come from the scene text, not from speech recognition. Each sentence's start and end come from its measured WAV. A sentence longer than two lines is split at punctuation, and its time is shared in proportion to character count.
- **Limits**: at most 2 lines and about 32 characters per line for English; Bangla lines are kept shorter because the glyphs are wider. Each cue stays on screen at least 0.8 s.
- **Rendering**: each cue becomes a transparent PNG made by the Template Renderer, in brand fonts, with an outline or box for legibility. FFmpeg overlays it during its time window. This is used for **both languages**, giving one code path. FFmpeg's own subtitle renderer (libass) has an open report of Bangla conjuncts rendering wrongly (FFmpeg ticket #8738). A browser shapes Bangla correctly.
- **Placement**: inside the platform safe zone, above the area covered by captions and buttons. Safe-zone margins are configuration values and are adjusted when platforms change their layout.
- **Also delivered**: `subtitles.srt`, for platforms that accept a separate caption file.
- **Uploaded voiceovers**: if the user uploads a human recording instead of using TTS, faster-whisper on CPU finds the sentence timings. English timings are reliable; Bangla must be checked by eye.

## Music

- Tracks come only from the Music Library. Each track has a license record: source, license, attribution text, allowed platforms and proof. A track without a record is never used. If attribution is required, the text is added to the caption automatically.
- The track is chosen by the plan's `music_mood` and must be at least 20 s long.
- It is cut to 20 s from a chosen start point, with a 0.5 s fade-in and a 1.5 s fade-out.
- It is **ducked** under the voice with FFmpeg's `sidechaincompress`, so it drops while someone speaks and rises in pauses. The base level sits well below the voice.
- The final mix is normalized with FFmpeg's `loudnorm` to about −14 LUFS integrated, with true peak at or below −1 dBTP. These are common targets for social platforms; platforms differ, so the value is configurable.

Royalty-free libraries each have their own terms. Some forbid use on certain platforms, require attribution or register tracks with content-ID systems. Read and record the license of each track before adding it.

## Motion and transitions

- Each scene image is prepared at 1296 × 2304, 20% larger than the frame. That leaves room to move without showing edges, and avoids the jitter of zooming a small image.
- Motion types are slow zoom in, slow zoom out, pan left or right, pan up. The storyboard picks one per scene; the hook gets the fastest. The CTA end card stays static or uses a very gentle scale.
- Transitions use FFmpeg's `xfade` at 0.4 s, with `fade` by default. Brands may pick `slideleft`, `slideup` or `smoothleft` in their profile.
- On-screen text cards (hook, benefit lines) are template-rendered PNGs that appear with a short fade. They stay inside the safe zone and never sit under a subtitle.

## Brand elements

- **Logo bug**: a small logo in the profile's chosen corner, about 85% opacity, on scenes 1–3. It is checked by QC on sampled frames.
- **End card** (scene 4): rendered by the Template Renderer with the large logo, CTA and contact line. All are locked text from the brief, never AI text.
- **Colors and fonts**: text cards and subtitle boxes use the brand palette and fonts from the render pack.

## FFmpeg composition

Composition runs in **two passes** to keep filter graphs small, RAM low and edits cheap.

**Pass 1, one clip per scene** (four short FFmpeg runs):

- Input: the scene image, its text card PNGs and (scenes 1–3) the logo.
- Filters: scale to 1296 × 2304, a per-frame crop for zoom or pan down to 1080 × 1920, timed overlays for text cards and logo.
- Output: `scene_n.mp4`, 30 fps, high quality (CRF about 18), the length of its window plus the crossfade halves.

**Pass 2, the final reel** (one FFmpeg run):

- Video: `xfade` chain across the four clips → subtitle card overlays with `enable='between(t,start,end)'`.
- Audio: voice WAVs placed with `adelay` → music trimmed and faded → `sidechaincompress` ducking → `amix` → `loudnorm`.
- Encode: H.264 (libx264), High profile, `yuv420p`, 30 fps, CRF about 20, AAC 48 kHz stereo, about 192 kb/s, `-movflags +faststart`.

Editing one scene's text or picture re-renders only that scene's clip plus pass 2. Intel Quick Sync (`h264_qsv`) may shorten encoding on this CPU. It needs an FFmpeg build with QSV support and working drivers, and is tested in Phase 0 before it is relied on.

## Validation

| Check | Tool | Pass condition | If it fails |
|---|---|---|---|
| File decodes completely | `ffmpeg -v error -i out.mp4 -f null -` | No errors | Re-run pass 2 once |
| Dimensions | ffprobe | 1080 × 1920 | Blocking; fix and re-render |
| Duration | ffprobe | 20.0 s ± 0.1 s | Blocking; re-run timing, then pass 2 |
| Frame rate | ffprobe | 30 fps, constant | Blocking |
| Codecs | ffprobe | H.264 `yuv420p` video; AAC audio | Blocking |
| Audio present | ffprobe | Audio stream exists, 48 kHz | Blocking |
| No dead air in voice | `silencedetect` within voice windows | No silence over 1.0 s inside a voice window | Warning |
| No black frames | `blackdetect` | No black run over 0.3 s | Warning |
| Loudness | `ebur128` measurement | Within ± 2 LU of target | Warning |
| Logo present | Frames sampled at 1 s, 8 s and 18 s; logo region versus logo mask | Found in scenes 1–3 and on the end card | Blocking |
| Subtitle sync | Cue times versus measured sentence times | Each cue within 0.1 s of its sentence | Warning |
| Voice matches script (optional) | faster-whisper transcript versus script | High word overlap (English) | Warning |

## Bangla voiceover options

| Option | Runs | License and terms (checked 22 December 2026) | Notes |
|---|---|---|---|
| Piper `bn_BD` voice | Local, fast | Engine GPL-3.0 (current fork). A mirror reports the voice as CC BY-SA 4.0; confirm on the official model card. | First candidate. Quality is tested in Phase 0. |
| Indic Parler-TTS (AI4Bharat) | Local, much slower than Piper on CPU | Apache-2.0 according to its Hugging Face card (another listing says MIT); confirm before use | Likely more natural; test speed on this laptop |
| Azure AI Speech, bn-BD voices (Nabanita, Pradeep) | Hosted | The free F0 tier lists 0.5 million neural characters per month. Whether these voices count against that allowance is unconfirmed. Text leaves the machine. | Needs the brand's `hosted_all` data policy |
| Meta MMS-TTS (Bengali) | Local | CC BY-NC 4.0, non-commercial | Not suitable for client work |
| Uploaded human recording | — | Owned by the company | Always works; timings from faster-whisper |

## Performance (estimates for this laptop)

| Step | Time |
|---|---|
| 4 scene visuals, hosted, overlapping | 1–2 min |
| Voice, 4 scenes | about 10 s |
| Timing plan | under 1 s |
| Text cards and subtitle cards (about 15 PNGs) | 15–30 s |
| Pass 1, four scene clips | 1–2 min |
| Pass 2, final reel | 1–2 min |
| QC | 10–20 s |
| **Total per reel** | **about 4–8 minutes** |

## Inputs and outputs

| Input | Output |
|---|---|
| Reel entry from the ContentPlan (scenes, lines, on-screen text, prompts, music mood) | `reel_1080x1920.mp4` (H.264 + AAC, 20.0 s) |
| BrandContextPack render pack and QC rules | `subtitles.srt`, cover image (frame from scene 1 with the hook) |
| Scene visuals from the image pipeline or uploads | `timing.json` (windows, offsets, cue times) |
| Music track with license record | QC report; provenance including music license and voice model |

## Component responsibilities

| Component | Responsibility |
|---|---|
| Job Worker | Runs the steps and the timing fit; decides retries and fallbacks |
| Image pipeline | Scene visuals at 1296 × 2304 |
| Voice Engine (Piper TTS) | WAV per sentence and its duration |
| Subtitle Builder | Cues, SRT, cue cards through the Template Renderer |
| Template Renderer | Text cards, subtitle cards, end card |
| Music Library | Licensed track selection and attribution |
| Video Composer (FFmpeg) | Motion, transitions, overlays, audio mix, encoding |
| QC Engine | Validation table above |

## Error and fallback handling

| Failure | Handling |
|---|---|
| A scene visual fails | The image pipeline's provider chain; at worst a template background with the scene's on-screen text |
| Voice generation fails | Retry once. Then the next voice option allowed by the data policy. Then the reel is made **without voiceover**: on-screen text and music only, timed by the storyboard targets, flagged in review. |
| Script too long for 20 s | Faster speaking rate, then LLM shortening (twice), then flagged for a human edit |
| No suitable licensed music | Voice-only reel, flagged in review |
| Subtitle cards fail to render | Reel without burned-in subtitles plus the SRT file, flagged in review |
| Pass 1 or pass 2 fails | Retry once. Then **simplified mode**: static scenes with crossfades, no motion, fewer overlays. Then fail with the FFmpeg error log attached. |
| FFmpeg runs out of memory or is killed | Retry after other heavy tasks finish; simplified mode next |
| Duration or size wrong after rendering | Re-run timing and pass 2 once; if still wrong, fail with details (this points to a bug, not bad luck) |
| User cancels during rendering | The FFmpeg process tree is stopped, partial files deleted, task marked cancelled |
