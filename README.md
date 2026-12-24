# AI Content Harness: image posts by command

A local tool that turns one plain sentence, typed or spoken in Bangla, into finished social media image posts.
It works for any brand, or for no brand at all, and runs on this laptop (ThinkPad X13, no NVIDIA GPU).
The heavy steps (writing the copy, the background picture, turning speech into text) use Cloudflare Workers
AI's free daily allocation. If Cloudflare can't be reached, the copy is written by the local model instead,
which is slower.

**The picture model makes the picture; the template makes the message.** The AI picture never contains
text. Microsoft Edge draws every word (Bangla shaped correctly), the logo or brand name, and the call to
action from the template.

## দ্রুত শুরু (Quick start)

ডেস্কটপে **AI Content Studio** আইকনে ডাবল-ক্লিক করুন। সব চালু হবে, ব্রাউজারে Studio খুলবে। আগে থেকেই চালু
থাকলে শুধু Studio খুলবে। বন্ধ করতে **AI Content Studio বন্ধ** আইকন।

তারপর কমান্ড বক্সে এক লাইনে লিখুন বা 🎤 চেপে বলুন:

| বলুন | যা হবে |
|---|---|
| "ঈদের শুভেচ্ছা পোস্ট বানাও" | ব্র্যান্ড ছাড়া সাধারণ ডিজাইনের একটা পোস্ট |
| "রহিম বেকারির নতুন কেকের পোস্ট, ফোন 01712-345678" | "রহিম বেকারি" ব্র্যান্ড তৈরি হবে (নাম-চিপ, ফুটারে ফোন), তারপর পোস্ট |
| "সোনারগাঁও ইউনিভার্সিটির ভর্তির ২টা পোস্ট বানাও" | চেনা ব্র্যান্ডের লোগো, রং আর তথ্য দিয়ে ২টা পোস্ট |
| "হেডলাইন ছোট করো" · "হেডলাইনে "২৮টি ক্লাব" রাখো" | শুধু লেখা বদলাবে, ছবি একই থাকবে |
| "ছবি বদলাও" · "২ নম্বরটার ছবি বদলাও" | নতুন AI ছবি |
| "আরও সুন্দর করো" · "অন্যভাবে দেখাও" | আরও ২টা বিকল্প: একই লেখা, অন্য ডিজাইন, নতুন ছবি। একটা সেভ করলে বাকিগুলো সরে যায় |
| "ডিজাইন বদলাও" · "বোল্ড ডিজাইনে দাও" · "স্প্লিট ডিজাইন করো" | ডিজাইন বদলাবে, ছবি একই থাকবে |
| "স্টোরি সাইজও দাও" · "স্টোরি সাইজ বাদ দাও" | 1080×1920 Story ফাইল যোগ বা বাদ |
| "ভর্তির ৪ স্লাইডের ক্যারোসেল বানাও, স্টোরিসহ, বোল্ড ডিজাইনে" | ২–৫ স্লাইডের ক্যারোসেল (কোণে ১/৪, ২/৪…); ক্যাপশন শুধু প্রথম স্লাইডে |
| "সেভ করো" · "সবগুলো সেভ করো" | অনুমোদন; ফাইল লাইব্রেরিতে যাবে |
| "২ নম্বরটা বাদ দাও" · "থামাও" · "কতদূর?" | বাদ / কাজ বন্ধ / অবস্থা |
| "রহিম বেকারির রং লাল করো" · "ফুটারে www.rahim.com দাও" | ব্র্যান্ডের সেটিং বদলাবে |
| "রহিম বেকারির লেখা অনলাইনে পাঠিও না" | ওই ব্র্যান্ডের লেখা এই ল্যাপটপেই তৈরি হবে (ধীর) |
| 📎 চেপে ছবি দিন | যে ব্র্যান্ড নিয়ে কথা হচ্ছে তার লোগো; ব্র্যান্ড এখনো শুরুর রঙে থাকলে লোগো থেকে রংও নেবে |

প্রতিটা পোস্ট কার্ডে সেভ / নতুন ছবি / বাদ / ক্যাপশন কপি বোতাম আর ZIP ডাউনলোড আছে। সব ঘর পূরণ করে ব্রিফ দিতে
চাইলে "বিস্তারিত ফর্ম" (`/new`)।

From PowerShell instead of the icon:

```powershell
cd "C:\agentic harness project"
powershell -ExecutionPolicy Bypass -File .\start.ps1     # -NoBrowser to skip opening the Studio
powershell -ExecutionPolicy Bypass -File .\stop.ps1
powershell -ExecutionPolicy Bypass -File .\install-shortcut.ps1   # makes the two desktop icons again
```

`start.ps1` rebuilds the Studio by itself when its code changed, and restarts everything if only part of it
is running.

## How fast

Measured on this laptop through the Studio, 24 Dec 2026:

| Step | Time |
|---|---|
| New post, from command to finished picture | 21–37 s |
| Change the text | about 10 s |
| New picture | about 9 s |
| Two alternatives ("আরও সুন্দর করো") | about 15 s (two new pictures) |
| Change the design or add the Story size | about 5–6 s (the picture is kept) |
| Carousel of 2 slides | about 27 s |
| Approve | about 1 s |
| Same post with the local model only (offline, or a brand kept on the laptop) | about 5–6 min |

The slow part was never the picture (about 4 s). It was the local text model on the CPU. Fine-tuning would
not change that, so the copy is now written by a hosted model first.

## What runs

| Part | Address | What it does |
|---|---|---|
| Studio (Next.js) | http://127.0.0.1:3000 | Command box, post cards, job list, library, brand pages, Management Console |
| API (FastAPI) | http://127.0.0.1:8000 (`/docs`) | Commands, voice, briefs, jobs, files; events over SSE; management endpoints |
| Worker | (no port) | Runs the steps: plan, picture, template, QC |
| Cloudflare Workers AI | (internet) | Copy: `@cf/google/gemma-4-26b-a4b-it` · Picture: FLUX.1 schnell · Voice: `whisper-large-v3-turbo` |
| Ollama | 127.0.0.1:11434 | Backup copy writer `qwen3:4b` on the laptop |

Everything on this laptop listens on 127.0.0.1 only. Data lives in `data\` (SQLite database, job files,
library, saved commands in `data\commands\`). Logs: `data\logs\api.log`, `worker.log`, `studio.log`.

## What goes to Cloudflare

| What | When |
|---|---|
| Your voice recording | Every time you press 🎤 (it is turned into text there) |
| The command sentence | To understand it, unless it names or is about a brand kept on the laptop. Short commands ("সেভ করো", "ছবি বদলাও") and privacy commands are understood on the laptop by fixed rules and never go out |
| The brief and the brand's facts, voice and rules | When the brand's privacy setting is `hosted_all` (the default for new brands, the unbranded profile and SU) |
| The English picture description | Unless the brand is `local_only` |

Each brand has one privacy setting, changed by command:

| Setting | Say | Effect |
|---|---|---|
| `hosted_all` | "…অনলাইন ব্যবহার করতে পারো" | Copy and picture on Cloudflare (fast) |
| `hosted_images` | "…লেখা অনলাইনে পাঠিও না" | Copy on the laptop (minutes); picture description still goes out |
| `local_only` | "…কিছুই অনলাইনে পাঠাবে না" | Nothing goes out; a brand-colour background replaces the AI picture |

**The free allocation.** Cloudflare gives 10,000 "neurons" a day (checked 24 Dec 2026), shared by copy, picture
and voice; it resets at 00:00 UTC. Measured use: about 10–15 per copy call, 57.6 per picture, 46.63 per minute
of voice. One post usually takes 70–100, which is roughly 100 posts a day. The harness stops using
Cloudflare at 90% of the allocation and falls back to the laptop model and template backgrounds. These are
Cloudflare's current terms, not a promise; check the Workers AI pricing page if they matter.

## How one post is made

1. **Command**: short commands ("সেভ করো", "ছবি বদলাও", "২ নম্বরটা…") are matched by rules, with no model.
   Anything else goes to the copy model with the list of known brands and the post in focus, and comes back
   as one action. A brand is used only if the sentence names it. An unknown name becomes a new brand.
2. **Plan**: three concepts, then headline, subline, CTA, caption, hashtags and an English picture
   description per post. Guardrails check it (Bangla share, banned words, claims, no new numbers or web
   addresses beyond the brand's confirmed facts, slot lengths). Up to two automatic repairs; if the model still
   fails, the job asks for the copy in a prefilled form.
3. **Picture**: Cloudflare FLUX.1 schnell. If Cloudflare is unavailable, the allocation is used up or the brand
   is `local_only`, a brand-colour background is used and the reason is shown on the post.
4. **Template**: Edge renders each platform size (1080×1350, 1080×1080, 1200×1200, and 1080×1920 when the
   Story size is on) from one of three designs in `templates/`: ক্লাসিক (`post_classic`, picture with words on a
   brand gradient), বোল্ড (`post_bold`, big centred words on a colour veil) and স্প্লিট (`post_split`, picture on
   top, words on a colour panel). Each design's `template.json` gives its Bangla name, the names a command may use
   and where the picture goes; the picture is cropped to that area, never stretched. Pictures arrive as 1024
   squares, so a Story shows a sharp square on top. The top-left chip shows the logo, or the brand name when there
   is no logo, or nothing for unbranded posts. A carousel slide shows its number in the top-right badge. Text that
   does not fit at the minimum size is reported, never cut silently.
5. **QC**: file opens, exact size, picture not blank, logo or name visible, text fits, banned words, brand
   colours (warning). A blank picture gets up to two automatic new pictures; other problems are flagged.
6. **Review**: by command or the card buttons. Approval copies the files, the caption and `provenance.json`
   into `data\library\{brand}\{yyyy-mm}\{post}\`.

Publishing is manual. Check each platform's current rules on labelling AI-generated images before posting.

**Free allocation.** Cloudflare's free Workers AI allocation is 10,000 neurons a day, shared by copy, pictures and
voice (check the current terms on Cloudflare's pricing page). One picture is about 58 neurons, so two alternatives
use about 115 and a carousel uses one picture per slide. Design changes, Story size and text edits reuse the
picture and use none. A post has at most six alternatives.

## Brands

- **No brand** (`general`): made automatically; no logo or name on the picture, copy written for the topic only.
- **New brand from a name**: say the name in a command. Colours start as navy/blue/yellow; phone numbers and web
  addresses in the sentence become confirmed facts and the footer. Change anything later by command, or add a
  logo with 📎: while the brand still has the starting colours, the logo's own colours become the brand colours
  (main colour darkened until white text on it is readable). Colours you chose are never replaced by a logo.
- **Sonargaon University** (`su`): seeded with its logo, colours, fonts and facts by
  `backend\scripts\seed_su_brand.py`.
- A brand's banned words are refused in the brief itself, before any model runs.

## Where the API key lives

The Cloudflare token and account id are in **Windows Credential Manager** (service `ai-harness`, names
`cloudflare_api_token` and `cloudflare_account_id`), stored with `backend\scripts\import_secrets.py`. They are
never written to the repository, the database or the logs, and API responses are filtered so a key cannot
leak through them.

`docs\aiapi.txt` still holds a copy of the token from setup. Delete that file; the harness does not need it.
To change the token later:

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\import_secrets.py path\to\file-with-token.txt
```

## Screens

| Screen | Use it to |
|---|---|
| কমান্ড (`/`) | The command box, voice, logo upload, post cards with buttons, status line (which services are in use) |
| সব কাজ (`/jobs`) | Every job, its status, and a health strip (Cloudflare copy, backup model, worker, picture service, Edge) |
| বিস্তারিত ফর্ম (`/new`) | A full brief with every field |
| Job page (`/jobs/{id}`) | Live steps, previews, QC report, fallback notes, edits, regenerate, approve or reject, ZIP download |
| Plan form (`/jobs/{id}/plan`) | Write the copy yourself when the model could not |
| লাইব্রেরি (`/library`) | Approved posts with files, captions and provenance |
| Brand page (`/brands/{id}`) | The brand profile the harness uses: logo, colours, facts, voice, rules |
| ম্যানেজমেন্ট (`/manage`) | Queue, tools on/off, models, guardrail events, usage against the free allocation (copy, picture, voice), traces with the exact prompts, prompt templates, system health |

## First-time setup (already done on this laptop)

1. Python 3.12: `py -3.12 -m venv backend\.venv`, then
   `backend\.venv\Scripts\pip install fastapi uvicorn pydantic httpx pyyaml pillow playwright keyring tokenizers python-multipart pytest`
2. Ollama, then `ollama pull qwen3:4b` (the backup copy writer)
3. Studio: `cd studio; npm install; npm run build`
4. SU brand: `backend\.venv\Scripts\python.exe backend\scripts\seed_su_brand.py`
5. Keys: `backend\.venv\Scripts\python.exe backend\scripts\import_secrets.py <file with the token>`
6. Desktop icons: `powershell -ExecutionPolicy Bypass -File .\install-shortcut.ps1`

Microsoft Edge must be installed (it is part of Windows 11). The microphone needs the browser's permission the
first time you press 🎤.

## Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

The suite uses fakes for the models, the picture service and speech, so it costs nothing and runs offline;
the render tests use the installed Edge.

## Troubleshooting

| You see | Do this |
|---|---|
| Status line says "ল্যাপটপের মডেল (ধীর)" | Cloudflare copy model not reachable (internet, token, or 90% of the daily allocation used). Posts still work, slower |
| 🎤 says the microphone is blocked | Allow the microphone for 127.0.0.1:3000 in the browser's site settings |
| 🎤 says Cloudflare is not set up | The token is missing from Credential Manager; run `import_secrets.py` |
| Voice text is wrong | Speak a little slower and closer, or type the command; Bangla speech recognition is not perfect |
| "Model qwen3:4b is not installed" | `ollama pull qwen3:4b` (only needed for the backup path) |
| Template background on a post | Read the note on the post: no token, daily allocation reached, `local_only` brand, or Cloudflare refused the prompt |
| Worker shows red in the health strip | Use the stop icon, then the start icon; see `data\logs\worker.log` |
| A tool turned off in the console | New jobs will not start until it is on again (Management → Tools) |

Design documents: `docs\README.md`, `docs\architecture\`, `docs\workflows\`. Implementation plan:
`docs\superpowers\plans\2026-12-24-image-harness-m1.md`.
