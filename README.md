<div align="center">

# Evera
### One chat. Every service.

A multi-agent AI concierge built for **Sahulat** · FemHack 2026 · AI & Data Science, Final level (Option 4)

**Designed and built by NIMRA IMRAN**

**Live:** https://evera-ai.vercel.app

![Evera hero](docs/screenshots/hero.jpg)

</div>

Book home services and doctor visits, ask Sahulat policy questions and pay bills in one chat, in English or Roman Urdu.
Five AI agents work as one team, every booking and payment waits for your confirmation, and every step is traced.

AI tools used (declared as the rules ask): Claude as coding assistant, ChatGPT for the agent images.

## Screenshots
| Agents switch every 5 seconds | Chat with "Behind the scenes" trace |
|---|---|
| ![Health agent](docs/screenshots/hero-health.jpg) | ![Chat and trace](docs/screenshots/chat-trace.jpg) |
| **Confirmed booking** | **About page** |
| ![Booked](docs/screenshots/chat-booked.jpg) | ![About](docs/screenshots/about.jpg) |

| Mobile home | Mobile chat |
|---|---|
| <img src="docs/screenshots/mobile-home.jpg" width="260"> | <img src="docs/screenshots/mobile-chat.jpg" width="260"> |

## What it does
| Area | How |
|---|---|
| Agents | Orchestrator + Home Services, Health, Policy & Support, Payment, with traced handoffs |
| Tools | `search_providers`, `check_availability`, `create_booking`, `cancel_booking`, `lookup_booking`, `retrieve_policy` (BM25 over the FAQ), `wallet_charge`, human-handoff ticket |
| Guardrails (in code) | Confirmation before any booking/payment, PKR 15,000 spend limit per chat, PII masked in logs and traces, refusal of prompt injection, other people's data and unsafe asks |
| Memory | Area and language remembered across turns; chats, bookings, wallet and traces in Postgres (Neon) |
| LLM | Groq models in order, then Gemini, then a rule-based parser (hybrid AI). 8 s per model, 15 s per chain, rate-limited or slow models cool down |
| UI | Landing page, chat (history search, rename, pin, delete, settings, bookings, demo wallet, "Behind the scenes" trace panel), About page. Mobile drawer layout |
| Location | Browser GPS with permission → nearest of 12 Karachi areas; if GPS is blocked, Vercel's IP location; else manual area picker |

## Architecture
![Architecture](docs/architecture.svg)

One-page synopsis: [docs/SYNOPSIS.md](docs/SYNOPSIS.md) · Slides: [docs/Evera-slides.pdf](docs/Evera-slides.pdf) · Eval: [eval/eval_report.md](eval/eval_report.md)

```
Browser (public/*.html) ──/api──► FastAPI (api/index.py on Vercel)
  guardrails → intent parser (Groq → Gemini → rules) → Orchestrator handoff
  → specialist agent → tools → pending action → user confirms → wallet/booking
  → Neon Postgres (users, chat_sessions, messages, bookings, transactions, traces, tickets)
  → Data Pack files (providers, slots, services, policy FAQ, booking lookup) read-only
```

## Log sample (PII masked)
```
turn=TMJASGCVK94 guard:input.check status=ok passed
turn=TMJASGCVK94 handoff:orchestrator -> home_services status=ok {"intent": "book_home"}
turn=TMJASGCVK94 tool:search_providers status=ok 6.6ms {"service": "AC Repair", "area": "DHA"}
turn=T9KQ2 llm:intent_parser status=ok 316ms answered by groq/openai/gpt-oss-120b
turn=T7XP1 guard:confirmation.required status=ok {"kind": "book"}
turn=T7XP2 guard:spend_limit.check status=blocked Session spend would be PKR 20,500, above the PKR 15,000 limit
turn=T7XP3 guard:input.check status=blocked Tried to change Evera's safety rules.
turn=T7XP4 memory:session_state.update status=ok {"area": "Gulshan-e-Iqbal"}
user said: "mera number [PHONE] hai, email [EMAIL]"
```

## Brand identity

Logo, colours, agent palette, typography and mockups for Evera.

![Evera stationery](docs/brand/mockup-stationery.jpg)
![Evera billboard](docs/brand/mockup-billboard.jpg)

Full case study: [Evera Brand Identity (PDF)](docs/brand/Evera-Brand-Identity-Case-Study.pdf)

## Share preview
Links to the site show a preview card on WhatsApp, LinkedIn, X and Facebook (Open Graph + Twitter tags, `public/og-image.jpg`, 1200×630).

![Share card](public/og-image.jpg)

## Data
From the provided **Sahulat Data Pack**: providers.json, provider_availability.csv, services.csv,
sahulat_policies_faq.md, bookings_lookup.xlsx (converted to JSON).
Created for this project: centre coordinates of the 12 areas (`core/location.py`),
PKR 20,000 demo wallet per account, PKR 15,000 spend limit. Payments are simulated; no real money moves.

## Run locally
```bash
pip install -r requirements.txt
cp .env.example .env          # add GROQ_API_KEY / GEMINI_API_KEY (optional)
cd api && uvicorn evera.app:app --reload   # open http://localhost:8000
```
Without `DATABASE_URL` a local SQLite file is used.

## Tests and evaluation
```bash
python -m pytest -q tests      # 29 automated tests
python eval/run_eval.py        # 10 scenarios → eval/eval_report.md
```
Current report: 10/10 in rule-based mode (no LLM key in the build environment). Re-run with keys for live latency and tokens.

## Deploy on Vercel
1. Push this folder to GitHub, then Vercel → Add New → Project → import the repo (Framework: Other).
2. Vercel → Storage → Create → **Neon Postgres** → connect to the project (adds `DATABASE_URL`).
3. Settings → Environment Variables: `GROQ_API_KEY`, `GEMINI_API_KEY`, `AUTH_SECRET` (any long random text), optional `GOOGLE_CLIENT_ID` for Continue with Google.
4. Deploy. Check `https://<your-app>.vercel.app/api/health`: `database: postgres`, `llm_enabled: true`.

## Known limitations
- Provider gender is not in the data, so a female-provider request is noted and passed to support.
- Slots exist only for 6–12 Dec 2026, as in the Data Pack.
- Agent images are AI-generated; small emblem styles differ slightly between agents.

## Security
- No API keys or passwords are in this repository. Keys live only in Vercel environment variables (`.env` is git-ignored, `.env.example` has empty values).
- Passwords are stored as salted PBKDF2 hashes; login tokens are HMAC-signed.
- Phone numbers, emails, CNIC and card numbers are masked before logging.

---
<div align="center">Built for Sahulat · Designed and built by <b>NIMRA IMRAN</b> · FemHack 2026</div>
