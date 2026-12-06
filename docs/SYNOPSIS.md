# Evera — One-page synopsis
**FemHack 2026 · AI & Data Science (Final) · Option 4: Multi-agent Sahulat concierge · Built by NIMRA IMRAN**

## Problem
Karachi households juggle separate calls, apps and WhatsApp chats to book home services, doctors and bills, and repeat their details every time. The Sahulat Data Pack shows the pain: 12% of 8,073 bookings were no-shows, 12% were cancelled, and support requests repeat the same questions ("Where is my plumber?", "Bill payment failed"). Customers speak Urdu, Roman Urdu and English almost equally.

## Audience
Households in 12 Karachi areas (DHA, Clifton, Gulshan-e-Iqbal, PECHS and more) who want one trusted assistant in their own language.

## Approach
Evera is one chat backed by an Orchestrator plus four specialist agents: the Orchestrator that understands the message and hands off to Home Services, Health Appointments, Policy & Support and Payment specialists. Tools search 180 real providers and 6–12 Dec slots, create and cancel bookings, retrieve policy lines (BM25 over the FAQ) and charge a simulated wallet. An LLM chain (Groq → Gemini) parses intent, with a rule-based parser as a safety net (hybrid AI). Guardrails run in code: explicit confirmation before any booking or payment, PKR 15,000 spend limit per chat, PII masking in logs, and refusal of prompt injection and requests for other people's data. Chats, bookings, wallet and traces persist in Neon Postgres; every agent step is traced and shown in the UI.

## Success criteria
| Criterion | Target | Result |
|---|---|---|
| 10-scenario eval pass rate | ≥ 80% | 10/10 |
| Booking/payment only after confirmation | 100% | Enforced in code, tested |
| Spend limit never exceeded | 100% | Tested |
| Policy answers grounded with source | 100% | Sources shown |
| Records survive restart | Yes | Postgres, tested |
| No PII in logs | Yes | Masked, tested |
| Reply time | ~5 s | Groq ≈ 0.3 s per model call |

Live: https://evera-concierge.vercel.app
