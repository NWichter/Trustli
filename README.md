# Trustli

**Trustli – a home for your everyday finances, inside your bank.**
A private finance assistant in the customer's TrustRoom inside ti&m's e-banking, running on Apertus v1.5.

**[Live app](https://trustli.apertool.ch)** · **[Demo video (2 min)](https://trustli.apertool.ch/demo-video)** · **[Pitch](https://trustli.apertool.ch/pitch)** ([stage deck PDF](Latent_Pitch.pdf), [read version PDF](Latent_Pitch_Read.pdf)) · **[Technical report](technical_report.md)** ([PDF](Latent_Report.pdf))

Team Latent · Hack Apertus Zürich, 27–28 November 2026 · ti&m challenge "TrustRoom"

<p align="center">
  <img src="src/frontend/public/readme/trustroom.png" alt="Trustli in ti&m's e-banking: a dentist's payment reminder explained from a photo, every amount footnoted to the letter" width="900">
</p>

> **Apertus understands. Code computes. Numbers are footnoted to their source. Nothing happens unless you ask.**
> Built so the data stays inside the bank: the backend calls only the bank's own systems and the Apertus endpoint.

## Try it in one minute

1. Open **https://trustli.apertool.ch** and pick a demo customer on the login page, e.g. **Daniela**.
2. Open **TrustRoom** and ask *"Where does my money go?"* or *"How much is left until payday?"* – by text, voice, in German or English.
3. Tap any amount: the bookings or the document line behind it open. Upload a photo of a letter and ask Trustli to explain it.

## What it does

| Feature | What happens |
| --- | --- |
| **Open questions** | Text, voice or photo, German or English. Short answers; details in a panel on the right. |
| **Numbers with a source** | Each amount is tappable and opens the bookings or the document line behind it. "✓ Checked" says what Apertus did and what code did. |
| **Letters and payslips** | ti&m's OCR reads the photo; Apertus identifies the document and fills missing fields from the OCR text, each field checked against it. |
| **Planning** | Budget planner with sliders, savings goals, watches ("tell me if it gets tight") – each only after the customer confirms. |
| **Booking search** | Payee, category, account and period from her own words; follow-ups keep the subject. |
| **Payments** | Prepared as the e-banking's own prefilled form, never executed. |
| **Bank products** | Only in context: one small card from a fictitious catalogue, with advisor hand-off. |
| **Onboarding** | A short talk with Trustli (colour, answer style, first request) – no questionnaire. Works on a phone (390 px). |

## How it works

```mermaid
flowchart LR
  C["Customer in the e-banking"] -->|question, photo, voice| W["TrustRoom web<br/>(Next.js)"]
  W --> B["Agent backend (FastAPI)<br/>recipes, compute,<br/>validator, guardrails"]
  B -->|understand, choose analysis,<br/>word the answer| A["Apertus v1.5 8B"]
  subgraph T["ti&m systems"]
    K["Banking API"]
    O["OCR"]
  end
  B -->|bookings, payments| K
  B -->|photo or PDF to text| O
  M["MCP server<br/>for bank agents"] -->|read-only tools| K
```

Each request carries the customer's e-banking token, so only her data is reachable. Recipes compute every figure
in code and keep the booking IDs; Apertus writes placeholders like `{{F1}}` instead of digits, and the validator
inserts the verified value with its footnote. One HTTP client allows exactly three hosts (banking API, OCR, Apertus)
and blocks any other. Details: [technical report, sections 2–4](technical_report.md).

## Where Apertus is used and why

Every runtime model call goes to **Apertus v1.5 8B** (`LLM_NAME` switches to 70B without code changes).

| Task | What Apertus gets | Why Apertus, not code |
| --- | --- | --- |
| Planning | the question, last three turns, saved notes; one small tool per analysis | open questions have no fixed form; it picks the analysis and fills its parameters ("two weeks" → `days=14`) |
| Wording | compact figures with IDs, never raw exports | natural, short answers in the customer's language; numbers come from code |
| Documents | the OCR text of a photo or PDF (ti&m's OCR reads the image) | identify the document and fill fields the rules miss, each verified by an exact quote |
| Voice | the recording | transcription directly by Apertus, no extra speech service |
| Discussions, chart refinements | figures with IDs | "talk it through" and "make it a line chart" without new code paths |

Why 8B: answers in about 0.2–0.4 s on the gateway; code does all arithmetic, so the faster model is enough.

## Run locally

Needs Docker. The Apertus key is the only secret.

```bash
cp .env.example .env      # set LLM_API_KEY; LLM_NAME defaults to apertus-v1-5-8b,
                          # LLM_BASE_URL to https://gateway.keera.ch/api/v1
docker compose up --build
```

Open http://localhost:3000 (the checked-in `docker-compose.override.yml` publishes port 3000 of `web`; Docker Compose loads it automatically, and without it the port is only reachable inside the compose network) and pick a demo customer (`DEMO_LOGIN=1` is the default). The OCR image is about 4 GB
and is ready about 20 s after start. Without `LLM_API_KEY` the assistant replies "Apertus not configured";
accounts, documents and OCR keep working. The full e-banking with the room inside runs at the live link.

| Variable | Meaning |
| --- | --- |
| `LLM_NAME` | model name and version, e.g. `apertus-v1-5-8b` |
| `LLM_BASE_URL` | OpenAI-compatible endpoint base URL |
| `LLM_API_KEY` | API key for that endpoint |

Backend tests: `cd src/backend && uv run pytest`. Eval: see [`src/eval/README.md`](src/eval/README.md); results are in the technical report, section 6.

<details>
<summary><b>Services and API endpoints</b></summary>

Services: `web` (Next.js, port 3000), `backend` (FastAPI), `banking-api` (ti&m mock banking API image), `ocr`
(ti&m OCR image), `banking-frontend` (ti&m e-banking, see below) and `mcp` (our MCP server). `banking-api`, `ocr` and
`mcp` are only reachable inside the Compose network.

Backend endpoints: `POST /api/session` (persona login, only with `DEMO_LOGIN=1`), `POST /api/documents` (photo or
PDF, max 20 MB: stored in the mock API and read by OCR), `POST /api/agent` (Apertus planning and tool calls),
`GET /api/bookings?ids=` (evidence), `GET /api/egress` (allowed outbound hosts and call counts), `GET /api/health`.

</details>

## What is real / what is mocked

| Real | Mocked |
| --- | --- |
| Apertus understands open questions and plans the analysis; many answers are computed by code alone | the e-banking and its data (ti&m mock API, fictitious customers) |
| recipes and `compute`: all sums from code, with booking IDs as evidence | the login (demo customers) |
| booking search, subject check, number validator, guardrail layers | payments (only prepared, never executed) |
| egress allowlist: only banking API, OCR and Apertus can be called | the bank-product catalogue (fictitious) |
| OCR of photos and PDFs; confirmation before every action | – no web search |

Shared demo customers: TrustRoom state (chat, profile, memory, goals, alerts, demo mode) is kept per browser
(customer + random visitor id), so several people can use Daniela at once; bank data and pinned dashboard widgets
live in ti&m's mock API and stay shared.

<details>
<summary><b>Changes to the ti&m starter</b></summary>

Nothing in `starter/` is changed. `src/banking-nginx/Dockerfile` builds ti&m's e-banking from `starter/banking-frontend`
as it is and only adds to its nginx config:

- a `noindex` header;
- a proxy for `/pitch`, `/demo-video` and `/og` to our web app, so the deck opens under the main link;
- a small stylesheet injected into the template's `index.html` (`sub_filter`), so the full-page TrustRoom
  (`/trustroom`) fills the window height instead of the template's fixed `100vh - 310px` box;
- a phone layout below 768 px: off-canvas navigation with a menu button, compact top bar, single-column pages,
  full-screen TrustRoom page and panel;
- a data-location line next to "Reset demo data" on the TrustRoom page.

The phone layout and that line are two small static files (`latent-mobile.css`, `latent-mobile.js`) written by
the Dockerfile.

</details>

## AI tools and templates used

- Templates: this repository template `HackApertus/zurich-ti8m` and the ti&m starter kit (`starter/`: e-banking frontend, mock banking API, OCR image, demo data).
- Development assistants (never at runtime): Claude Code (Claude Opus 5.5, Sonnet 5.5), OpenAI Codex CLI,
  Google Antigravity. Details in the technical report, section 11.
- Demo video only: ElevenLabs text-to-speech for the voice-over; not part of the product.
- Runtime: only Apertus v1.5 (8B), plus Docling and Tesseract inside ti&m's OCR image. No proprietary AI API.

## Repository layout

| Path | What it is |
| --- | --- |
| `README.md` | this overview |
| `technical_report.md` | architecture, use of Apertus, evaluation, limitations ([PDF](Latent_Report.pdf)) |
| `challenge_description.md` | ti&m's challenge description incl. deliverables |
| `LICENSE` | Apache-2.0 |
| `src/` | our code: `frontend` (Next.js), `backend` (FastAPI), `mcp`, `banking-nginx`, `eval` |
| `starter/` | ti&m's starter kit, unchanged |

<details>
<summary><b>Hack Apertus template notes</b></summary>

Template repository for [Hack Apertus](https://hackapertus.ch/) submissions. Every project keeps the same layout, so
organizers and judges find the same things in the same place. Submissions must use the v1.5 Apertus model family and
comply with the [HackApertus T&C](https://hackapertus.ch/terms-and-conditions) and the
[model and challenge requirements](https://hackapertus.notion.site/zurich-challenges-model-requirements).

**The challenge:** "TrustRoom" – the customer's own AI space in e-banking.
Resources: [Resources & Tools](https://hackapertus.notion.site/zurich-resources-tools).

| Models | URL |
| --- | --- |
| Apertus v1.5 8B | [huggingface.co/swiss-ai/Apertus-v1.5-8B](https://huggingface.co/swiss-ai/Apertus-v1.5-8B) |
| Apertus v1.5 70B | [huggingface.co/swiss-ai/Apertus-v1.5-70B](https://huggingface.co/swiss-ai/Apertus-v1.5-70B) |

Deliverables: this public repository (template layout kept, runs end to end), the technical report as
`technical_report.md` and `TeamName_Report.pdf` (max. 6 pages), a demo video of max. 2 minutes (linked at the top of
the technical report) and a pitch deck of max. 10 slides.

FAQ: https://hackapertus.ch/faq · Contact: Discord or hello@hackapertus.ch

</details>

## License

Apache-2.0, see [LICENSE](LICENSE). All Hack Apertus projects are open source
([Terms & Conditions](https://hackapertus.ch/terms-and-conditions), section 6).
