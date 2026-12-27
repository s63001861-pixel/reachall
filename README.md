# ReachAll

**Product recalls that do not stop at "email sent".** ReachAll finds every buyer of a bad batch, keeps chasing until each one proves they are safe, refunds them, and leaves a record that shows if anyone edits it.

[![CI](https://github.com/s63001861-pixel/reachall/actions/workflows/ci.yml/badge.svg)](https://github.com/s63001861-pixel/reachall/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688)
![React](https://img.shields.io/badge/React-TypeScript-61DAFB)
![n8n](https://img.shields.io/badge/n8n-workflows-EA4B71)

![A recall running on the live wall](docs/demo.gif)

## Contents

- [The problem](#the-problem)
- [What ReachAll does](#what-reachall-does)
- [Try it in two minutes](#try-it-in-two-minutes)
- [Screens](#screens)
- [Architecture](#architecture)
- [The life of one case](#the-life-of-one-case)
- [The chase rules](#the-chase-rules)
- [Machine learning](#machine-learning)
- [Engineering decisions](#engineering-decisions)
- [API](#api)
- [Data model](#data-model)
- [Security and privacy](#security-and-privacy)
- [Configuration](#configuration)
- [Deploy](#deploy)
- [Tests](#tests)
- [Project layout](#project-layout)
- [Limits](#limits)

## The problem

A batch of chargers starts overheating. The company emails the buyers and calls the recall done. But an email that was never opened protects nobody: the charger is still plugged in beside someone's bed.

A recall has succeeded only when each unit is out of use. That takes a process that remembers every buyer, tries again in a different way when ignored, asks for evidence, pays people back without forms, and can show afterwards what was done and when. ReachAll is that process, built as a workflow.

## What ReachAll does

| Step | What happens |
|---|---|
| **1. Spot** | Complaints are compared with units sold, and a batch that stands out statistically is flagged |
| **2. Launch** | One click opens a case for every paid order and takes the batch off sale in the same transaction |
| **3. Chase** | Email, SMS or WhatsApp, then a reminder on another channel, and finally a call ticket for a person |
| **4. Prove** | The buyer writes a one-time 4-digit code on paper and photographs it beside the disabled product |
| **5. Check** | A small neural network reads the code; reused or unclear photos go to a human |
| **6. Refund** | An accepted photo queues a Razorpay (test mode) refund. No claim form |
| **7. Account** | Every step is written to a hash-chained ledger and summed up in a report with CSV export |

## Try it in two minutes

No pen, paper or API keys are needed.

1. Start the app (below) and press **Open the live demo**.
2. Open the **demo shop** and buy a charger. The name and email are already filled with made-up values.
3. In **Batches**, press **Start recall** on the flagged batch.
4. Open **Live wall**. Each parcel is one buyer. Yours has a black outline.
5. Click your parcel, then **Open the buyer's page**.
6. Press **I have stopped using it**, then **Use a sample photo**. Or try **cheat with a wrong code**.
7. See flagged photos in **Photo checks**, then open **Proof report** and **secretly edit one record** to watch the seal break.

```bash
git clone https://github.com/s63001861-pixel/reachall.git
cd reachall
python start.py          # creates a venv, builds the web app, serves http://localhost:8000
```

Needs Python 3.11+ and Node 20+. Or with containers: `docker compose up --build`. The demo password is `demo`.

## Screens

**Live wall.** One parcel per buyer, coloured by how close they are to safe.

![Live wall](docs/wall.png)

**Photo checks.** Anything the machine is unsure about, with the reason.

![Photo checks](docs/photo-checks.png)

**Tamper check.** One record edited behind the application's back.

![Report showing an edited record](docs/tampered.png)

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    console[Staff console]
    buyer[Buyer page]
    shop[Demo shop]
  end
  subgraph Server["FastAPI service"]
    api[REST API and live stream]
    rules[Recall rules]
    cnn[Code reader, ONNX]
    worker[Outbox worker]
  end
  db[(Postgres or SQLite)]
  console <--> api
  buyer -->|photo| api
  shop --> api
  api --> rules
  rules --> cnn
  rules --> db
  worker --> db
  worker --> rzp[Razorpay refunds]
  worker --> hub[HubSpot tickets]
  worker --> mail[Email]
  worker -->|signed events| n8n[n8n]
  n8n -->|chase loop| api
  n8n --> chat[Team chat]
```

| Layer | Choice |
|---|---|
| Backend | Python, FastAPI, SQLAlchemy 2, Pydantic |
| Database | SQLite for one-command runs, PostgreSQL in Docker Compose and CI |
| Frontend | React, TypeScript, Vite |
| Workflow automation | Built-in worker, or n8n driving the same rules over HTTP |
| Integrations | Razorpay (test mode), HubSpot CRM, SMTP email, n8n webhooks |
| ML | CNN trained in JAX, exported to ONNX, run with onnxruntime; OpenCV for image work |
| Delivery | Docker, GitHub Actions, Render blueprint |

## The life of one case

```mermaid
stateDiagram-v2
  [*] --> unreached: recall launched
  unreached --> contacted: first message
  contacted --> opened: link opened
  contacted --> escalated: messages ignored
  opened --> stopped: "I have stopped using it"
  escalated --> opened: link opened
  stopped --> safe: photo accepted
  stopped --> review: photo doubtful
  review --> safe: staff accepts
  review --> stopped: staff rejects, new code
  safe --> [*]: refund queued
```

A payment that lands just after launch still creates a case, so a buyer cannot slip through that gap. When every case is safe, the recall closes by itself.

## The chase rules

| Severity | First wait | Messages before a person calls |
|---|---|---|
| Critical | 4 hours | 3 |
| High | 12 hours | 4 |
| Moderate | 24 hours | 4 |

Each wait is 1.5 times the one before. No case gets more than 10 messages. In the demo, buyers who are not simulated are never sent a burst of reminders by the sped-up clock.

## Machine learning

Four small models, each with the number it was measured at.

| Model | Job | Result | Measured on |
|---|---|---|---|
| **Code reader** (CNN) | Read the handwritten code | 99.3% per digit; 92% of whole photos | 10,000 unseen MNIST digits; 500 drawn photos |
| **Code check** | Keep wrong codes out | One-digit-off accepted 0.14% of the time | 700 drawn photos |
| **Reuse detector** (DCT perceptual hash) | Catch a recycled photo | Edited copies differ by at most 6 bits, different photos by at least 34; cutoff 16 of 256 | 400 drawn photos |
| **Channel picker** (Thompson sampling) | Choose email, SMS or WhatsApp | 50% answer the first message, against 27% and 42% for two fixed orders | 400 simulated recalls |
| **Batch radar** (exact test on two Poisson rates, Bonferroni corrected) | Flag an unsafe batch | Under 3% of checks raise a false alarm | 400 simulated catalogues |

The code reader does not know which code to expect, so a match is independent evidence. Anything unclear, mismatched, reused or above the automatic refund limit goes to a person.

Reproduce the numbers:

```bash
python ml/train_digits.py --data <mnist folder>
python ml/evaluate_photos.py --data <mnist folder>
python ml/evaluate_channels.py
```

## Engineering decisions

**Transactional outbox.** A side effect (refund, message, ticket, event) is saved in the same database transaction as the change that caused it, with a unique key. A crash cannot lose a refund, and the same refund is never queued twice.

**Idempotent money.** Refunds carry a Razorpay idempotency header. Razorpay webhooks are signature-checked and de-duplicated by event id.

**One set of rules for two engines.** The built-in worker and the n8n workflow call the same function to move a case, and it does nothing if nothing is due. Running both by mistake cannot message a buyer twice.

**Tamper evidence.** Each ledger entry stores the SHA-256 of its content and of the entry before it. Editing, deleting or reordering breaks the chain. The latest hash also leaves the system with n8n events, as an outside witness.

**Server-sent events** push changes to the console. Traffic flows one way, so a WebSocket is not needed.

**Simulated buyers use the real code paths**, including uploading images the CNN has to read, so the demo exercises the product rather than a script.

## API

Interactive documentation is served at `/docs`.

| Area | Endpoints | Protected by |
|---|---|---|
| Console | `/api/overview`, `/api/recalls`, `/api/recalls/{id}/wall`, `/api/cases/{id}`, `/api/reviews` | Signed session cookie |
| Report | `/api/recalls/{id}/report`, `/api/recalls/{id}/report.csv` | Signed session cookie |
| Buyer | `/api/r/{token}`, `/opened`, `/stopped`, `/proof` | HMAC token in the link |
| Shop | `/api/shop`, `/api/shop/orders`, `/api/shop/paid` | Demo mode only, rate limited |
| Webhooks | `/api/webhooks/razorpay` | HMAC signature |
| Automation | `/api/automation/due`, `/cases/{id}/advance`, `/recalls/{id}/summary` | `x-automation-key` header |

n8n workflows and setup: [n8n/README.md](n8n/README.md).

## Data model

```mermaid
erDiagram
  PRODUCT ||--o{ BATCH : made_in
  BATCH ||--o{ ORDER : sold_as
  CUSTOMER ||--o{ ORDER : places
  BATCH ||--o{ COMPLAINT : receives
  BATCH ||--o| RECALL : has
  RECALL ||--o{ CASE : opens
  ORDER ||--o{ CASE : tracked_by
  CASE ||--o{ ATTEMPT : messaged
  CASE ||--o{ PROOF : uploads
  RECALL ||--o{ LEDGER_ENTRY : records
```

Also stored: channel statistics, the outbox and seen webhook ids.

## Security and privacy

- Sessions are signed, `HttpOnly`, `SameSite=Strict` cookies; state-changing calls need a custom header.
- Buyer links are HMAC tokens, so case numbers cannot be guessed into other people's pages.
- Login, shop and upload routes are rate limited. Uploads are capped at 8 MB and re-encoded, which drops location and other hidden data.
- A content security policy is set on every page. CSV export neutralises spreadsheet formulas.
- Outside demo mode the server refuses to start without strong secrets, and it only accepts Razorpay **test** keys.
- `PUBLIC_DEMO=1` switches off every real send, for a demo that strangers can use.

## Configuration

Copy `.env.example` to `.env`. Everything is optional in demo mode; anything left empty stays in practice mode.

| Variable | Purpose |
|---|---|
| `DEMO_MODE`, `PUBLIC_DEMO` | Seeded demo; safe public demo |
| `DATABASE_URL` | SQLite by default, or PostgreSQL |
| `PUBLIC_URL` | Address used in buyer links |
| `SECRET_KEY`, `ADMIN_PASSWORD`, `AUTOMATION_KEY` | Secrets, required outside demo mode |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Test-mode payments and refunds |
| `HUBSPOT_TOKEN` | Call tickets |
| `SMTP_*` | Email |
| `N8N_WEBHOOK_URL`, `N8N_SIGNING_SECRET`, `CHASE_ENGINE` | Workflow automation |

For live refunds, point the Razorpay webhook at `/api/webhooks/razorpay` with the events `payment.captured`, `refund.processed` and `refund.failed`.

## Deploy

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/s63001861-pixel/reachall)

[`render.yaml`](render.yaml) sets up one free web service from the Dockerfile with `PUBLIC_DEMO=1`. Free instances sleep when idle, so the first visit can take about a minute, and the demo data starts fresh after each restart.

## Tests

```bash
pip install -r backend/requirements.txt pytest
python -m pytest
```

21 tests cover the refund, fraud, tampering, webhook, access and escalation rules, plus a full simulated recall. CI repeats them on SQLite and PostgreSQL, builds the web app, builds the Docker image and checks its health.

## Project layout

```
backend/app/      API, rules, ledger, outbox worker, connectors, simulator
backend/app/ml/   code reader, photo maker, channel picker, batch radar
backend/tests/    rule and connector tests
frontend/src/     console, buyer page, demo shop
ml/               training and evaluation scripts
n8n/              importable workflows
```

## Limits

- Not yet tried on real phone photos or real buyers. Demo buyers are simulated, and the photo accuracy above is on drawn images.
- A correct photo shows the buyer took a new picture. It does not prove the product was destroyed.
- A cropped copy of a photo may pass the reuse check, though it still needs the right code.
- The hash chain cannot stop someone who rewrites the whole table; the hash sent outside is the defence.
- SMS and WhatsApp are simulated. Razorpay is test mode only.
- Runs as a single server process, because the demo clock and delivery loop live inside it.
