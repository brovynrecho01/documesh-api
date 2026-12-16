# DocuMesh API

**Production-ready Multi-Agent RAG & Document Workflow Orchestrator API with strict multi-tenant isolation, real-time SSE streaming, and per-tenant token & cost metering.**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-ASGI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/Neon_PostgreSQL-pgvector_768d-4169E1?logo=postgresql&logoColor=white)
![Google Gemini](https://img.shields.io/badge/Google_Gemini-google--genai-4285F4?logo=google&logoColor=white)
![Vercel](https://img.shields.io/badge/Vercel-Serverless_Fluid-000000?logo=vercel&logoColor=white)

---

## 🚀 Live Deployment

> **Status:** Live & Verified in Production (`APP_ENV=production`, `LLM_PROVIDER=gemini`, Neon PostgreSQL `pgvector` 768-dim)

| Resource | Live URL | Purpose |
| :--- | :--- | :--- |
| **Root Landing** | [https://documesh-api.vercel.app](https://documesh-api.vercel.app) | Service metadata & quick demo links |
| **Interactive Swagger UI** | [https://documesh-api.vercel.app/docs](https://documesh-api.vercel.app/docs) | Live OpenAPI playground (enabled in production) |
| **ReDoc Documentation** | [https://documesh-api.vercel.app/redoc](https://documesh-api.vercel.app/redoc) | Clean API reference view |
| **Health Check** | [https://documesh-api.vercel.app/health](https://documesh-api.vercel.app/health) | Runtime environment & active LLM provider status |

---

## What is DocuMesh API? & Core Capabilities

**DocuMesh API** is a headless, multi-tenant AI backend engineered for SaaS applications, legal/compliance teams, and internal enterprise knowledge platforms that need trustworthy question-answering over private documents.

### Problems Solved
1. **Unverified Hallucinations:** Naive RAG wrappers frequently fabricate claims outside retrieved documents. DocuMesh enforces a 3-stage **Retriever → Analyst → Verifier** pipeline with mandatory inline citations (`[Doc: <filename>, Chunk #<index>]`) and short-circuits gracefully when no matching chunks exist.
2. **Cross-Tenant Vector Leakage:** Shared vector stores risk exposing Client A's chunks to Client B. DocuMesh enforces **Strict Row-Level Tenant Isolation** from API key authentication (`X-API-Key` SHA-256) down to every `WHERE tenant_id = :tenant_id` SQL and `pgvector` `<=>` similarity query.
3. **Opaque AI Spending:** Production AI APIs require cost visibility per customer. DocuMesh tracks embedding and LLM token consumption per request and exposes per-tenant cost rollups via `GET /v1/usage/summary`.

### Who Is It For?
- **B2B SaaS Engineering Teams** embedding isolated document Q&A into multi-customer products.
- **Legal, Operations & Compliance Teams** querying SOPs, contracts, and policies with auditable source citations.
- **AI Platform Engineers** seeking a clean reference architecture for async FastAPI + `pgvector` + Vercel Serverless.

### Core Capabilities
- **Multi-Tenant API Key Auth:** Generates `dm_live_...` keys stored exclusively as SHA-256 hashes and verified in constant time (`hmac.compare_digest`).
- **Document Ingestion Pipeline:** Extracts text from `.pdf` (`pypdf`), `.md`, and `.txt` (up to 2MB) or raw JSON payloads, splits into overlapping 500-character chunks, embeds to 768-dimensional vectors, and indexes in `pgvector` with an HNSW cosine index.
- **3-Stage Multi-Agent RAG:** Cost-bounded pipeline (max 1 embedding call + 2 LLM calls) with zero-hallucination empty-retrieval short-circuiting.
- **Real-Time SSE Streaming:** Native Server-Sent Events (`text/event-stream`) streaming live stage transitions (`retrieving` → `analyzing` → `verifying` → `result` → `done`).
- **Token Metering & Observability:** Centralized pricing (`app/core/pricing.py`), `usage_logs` ledger, and pure-ASGI `X-Request-ID` & `X-Process-Time-Ms` response headers.

---

## Tech Stack & Free-Tier Infrastructure

Designed to run **100% on Free Tier** infrastructure with zero idle server costs:

| Layer | Technology | Role & Free-Tier Optimization |
| :--- | :--- | :--- |
| **API Framework** | Python 3.11+ & **FastAPI** | Async ASGI REST & SSE API with Pydantic v2 strict typing |
| **ORM & Migrations** | **SQLAlchemy 2.0 (Async)**, `asyncpg`, **Alembic** | Uses `NullPool` when `APP_ENV=production` to prevent Neon connection exhaustion |
| **Vector Database** | **Neon PostgreSQL** + **`pgvector` (`VECTOR(768)`)** | HNSW cosine index (`vector_cosine_ops`) with row-level `tenant_id` isolation |
| **LLM & Embeddings** | **Google Gemini (`google-genai` SDK)** | `gemini-2.5-flash` (chat) + `gemini-embedding-001` (`output_dimensionality=768`) |
| **Deterministic Testing** | **`LLM_PROVIDER=mock`** + `pytest-asyncio` | Offline normalized 768-dim mock embeddings & grounded mock synthesis |
| **Serverless Compute** | **Vercel Serverless (Python Fluid Compute)** | Single ASGI entrypoint (`api/index.py`) with `maxDuration: 60s` & native SSE |

---

## System Architecture

DocuMesh enforces strict **Layered Architecture** separation (`API Router → Service / Orchestrator → Repository → Database / AI Provider`):

```mermaid
flowchart TD
    Client["Client / Swagger UI (/docs)"] -->|"HTTPS / SSE + X-API-Key"| Edge["Vercel Serverless ASGI (api/index.py)\nObservability Middleware (X-Request-ID, X-Process-Time-Ms)"]
    Edge --> Auth["Auth Dependency (app/api/deps.py)\nSHA-256 Constant-Time X-API-Key Resolver"]

    Auth --> Ingest["Ingestion Service\nExtract (.pdf/.md/.txt) -> Chunk (500/50) -> Embed (768d)"]
    Auth --> Orch["Multi-Agent Orchestrator\nJSON & Real-Time SSE Streaming"]
    Auth --> UsageSvc["Usage Service\nGET /v1/usage/summary"]

    subgraph Pipeline["3-Stage Multi-Agent RAG Pipeline"]
        A1["1. Retriever Agent\nEmbed Query (768d) + pgvector (<=>)\nStrict WHERE tenant_id = :tenant_id"]
        A2["2. Analyst Agent\nContext-Bound Draft Synthesis"]
        A3["3. Verifier Agent\nFact-Check Guardrail & Inline Citations"]
        A1 --> A2 --> A3
    end

    Orch --> Pipeline

    subgraph Persistence["Neon PostgreSQL + pgvector"]
        Tenants[("tenants\n(api_key_hash)")]
        Docs[("documents & document_chunks\nVECTOR(768) + HNSW Index")]
        Ledger[("usage_logs\nTokens, USD Cost, Latency")]
    end

    subgraph AI["AIProvider Abstraction"]
        Provider["GeminiAIProvider (google-genai)\nor MockAIProvider (Deterministic)"]
    end

    Auth --> Tenants
    Ingest --> Docs
    Ingest --> Ledger
    Ingest --> Provider
    A1 --> Docs
    A1 --> Provider
    A2 --> Provider
    A3 --> Provider
    Orch --> Ledger
    UsageSvc --> Ledger
```

---

## End-to-End Workflow & API Reference

### Endpoint Reference

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | Public | Project landing info & interactive documentation links |
| `GET` | `/health` | Public | Application status, `env`, and active `llm_provider` |
| `POST` | `/v1/tenants` | `X-Admin-Secret` *(when configured)* | Create tenant & return one-time `dm_live_...` API key |
| `POST` | `/v1/documents/ingest` | `X-API-Key` | Ingest `.pdf`/`.md`/`.txt` (multipart ≤ 2MB) or JSON text |
| `GET` | `/v1/documents` | `X-API-Key` | List documents strictly owned by the authenticated tenant |
| `DELETE` | `/v1/documents/{document_id}` | `X-API-Key` | Cascade-delete a tenant-owned document (`404` otherwise) |
| `POST` | `/v1/workflows/run` | `X-API-Key` | Run Retriever → Analyst → Verifier (`stream: false` JSON or `stream: true` SSE) |
| `GET` | `/v1/usage/summary` | `X-API-Key` | Aggregated token counts, estimated USD cost, and `by_endpoint` breakdown |

### Step-by-Step `curl` Walkthrough

Set your target URL (local or live Vercel):

```bash
BASE_URL="https://documesh-api.vercel.app"
# Or locally: BASE_URL="http://localhost:8000"
```

#### Step 1 — Provision a Tenant & Issue an API Key
```bash
curl -s -X POST "$BASE_URL/v1/tenants" \
  -H "Content-Type: application/json" \
  -H "X-Admin-Secret: change_me_before_deploy" \
  -d '{"name": "Acme Legal Corp"}'
```

Export the one-time `api_key` returned in the response:
```bash
API_KEY="dm_live_<paste_generated_key>"
```

#### Step 2 — Ingest Documents (Raw JSON or Multipart File Upload)

**JSON Raw Text / Markdown:**
```bash
curl -s -X POST "$BASE_URL/v1/documents/ingest" \
  -H "X-API-Key: $API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "filename": "sop_refund_2026.md",
    "content": "Customer refund requests are eligible within 14 business days of purchase with a valid invoice."
  }'
```

**Multipart File Upload (`.pdf`, `.md`, `.txt` up to 2MB):**
```bash
curl -s -X POST "$BASE_URL/v1/documents/ingest" \
  -H "X-API-Key: $API_KEY" \
  -F "file=@./company_policy.pdf"
```

#### Step 3 — Run the Multi-Agent Workflow (Standard JSON)
```bash
curl -s -X POST "$BASE_URL/v1/workflows/run" \
  -H "X-API-Key: $API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "What is the maximum refund window for customers?",
    "top_k": 5,
    "stream": false
  }'
```

#### Step 4 — Run the Multi-Agent Workflow (Real-Time SSE Streaming)
```bash
curl -N -X POST "$BASE_URL/v1/workflows/run" \
  -H "X-API-Key: $API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "What is the maximum refund window for customers?",
    "top_k": 5,
    "stream": true
  }'
```

#### Step 5 — Check Per-Tenant Usage & Cost Summary
```bash
curl -s -X GET "$BASE_URL/v1/usage/summary" \
  -H "X-API-Key: $API_KEY"
```

---

## Local Setup & Vercel Deployment Guide

### 1. Local Setup (Mock Mode or Neon / Docker PostgreSQL)

```bash
git clone <your-repo-url>
cd documesh-api
python -m pip install -r requirements-dev.txt
cp .env.example .env
```

**Option A — Run Offline Automated Tests (Zero DB, Zero API Quota):**
```bash
python -m pytest -v
```

**Option B — Run Local Server with Docker PostgreSQL (`pgvector/pgvector:pg16`):**
```bash
docker compose up -d
python scripts/migrate.py
uvicorn app.main:app --reload --port 8000
```

**Option C — Run Against Neon PostgreSQL Directly:**
```bash
DATABASE_URL="postgresql://user:pass@ep-xxx.aws.neon.tech/neondb?sslmode=require" python scripts/migrate.py
uvicorn app.main:app --reload --port 8000
```

*(Preview migration SQL safely without connecting to a database: `python scripts/migrate.py --sql`)*

### 2. Deploy to Vercel (Free Hobby Tier)

1. **Provision Neon PostgreSQL** at [neon.tech](https://neon.tech) and run migrations once from your terminal:
   ```bash
   DATABASE_URL="postgresql://user:pass@ep-xxx.aws.neon.tech/neondb?sslmode=require" python scripts/migrate.py
   ```
   *(The initial Alembic migration automatically runs `CREATE EXTENSION IF NOT EXISTS vector;` and creates the `VECTOR(768)` HNSW index.)*
2. **Create a Gemini API Key** at [aistudio.google.com](https://aistudio.google.com/apikey).
3. **Push to GitHub & Import into Vercel** — Vercel automatically detects FastAPI (`app/main.py`), `vercel.json`, and `pyproject.toml` on Python Fluid Compute with `maxDuration: 60s`.
4. **Set Environment Variables** in Vercel Project Settings:

| Variable | Recommended Production Value | Description |
| :--- | :--- | :--- |
| `APP_ENV` | `production` | Enables SQLAlchemy `NullPool` for Neon serverless safety |
| `DATABASE_URL` | `postgresql://...@...neon.tech/neondb?sslmode=require` | Auto-normalized to `postgresql+asyncpg://` + SSL |
| `LLM_PROVIDER` | `gemini` | Switch to `mock` for zero-quota portfolio demos |
| `GEMINI_API_KEY` | `AIza...` | Google AI Studio API key (required when `LLM_PROVIDER=gemini`) |
| `GEMINI_CHAT_MODEL` | `gemini-2.5-flash` | Default chat synthesis & verification model |
| `GEMINI_EMBEDDING_MODEL` | `gemini-embedding-001` | Default embedding model (`output_dimensionality=768`) |
| `EMBEDDING_DIM` | `768` | Must match `VECTOR(768)` database schema |
| `ADMIN_SECRET` | `<strong-random-secret>` | Protects `POST /v1/tenants` via `X-Admin-Secret` |

5. **Verify Live Deployment:**
   - Open `https://<your-project>.vercel.app/` (returns service metadata & links).
   - Open `https://<your-project>.vercel.app/docs` to test every endpoint interactively via Swagger UI.
