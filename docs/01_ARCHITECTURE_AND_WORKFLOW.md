# 01 — Architecture & Development Workflow: DocuMesh API

> **Project:** DocuMesh API — Multi-Agent RAG & Document Workflow Orchestrator  
> **Stack:** Python 3.11+, FastAPI, SQLAlchemy (Async), PostgreSQL + `pgvector` (Neon), Vercel Serverless  
> **Execution Method:** AI Spec-Driven Development (PDD) via Antigravity Agent  
> **Target Deployment:** `https://<project-name>.vercel.app` (MVP)

---

## 1. High-Level System Architecture

DocuMesh API dirancang menggunakan **Clean / Layered Architecture** (`API Router → Service / Agent Orchestrator → Repository → Database / External LLM`) agar kode modular, mudah diuji (*unit & integration test*), dan kompatibel dengan lingkungan *stateless* **Vercel Serverless**.

```mermaid
flowchart TD
    Client["Client / Swagger UI / Frontend"] -->|"HTTP / SSE + X-API-Key"| API["FastAPI App (Vercel Serverless / Uvicorn)"]
    
    subgraph Middleware["Middleware & Auth Layer"]
        Auth["API Key Auth & Tenant Resolver"]
        ErrHandler["Global Exception Handler"]
    end

    API --> Middleware

    subgraph Pipelines["Core Service Layer"]
        Ingest["Document Ingestion Service\n(Extract -> Chunk -> Embed)"]
        Orch["Multi-Agent Orchestrator"]
        Meter["Token Metering & Cost Service"]
    end

    Middleware --> Ingest
    Middleware --> Orch
    Middleware --> Meter

    subgraph Agents["3-Step Multi-Agent Pipeline"]
        A1["1. Retriever Agent\n(pgvector Cosine Similarity)"]
        A2["2. Analyst Agent\n(Context-Bound Synthesis)"]
        A3["3. Verifier Agent\n(Fact-Check & Citation Guardrail)"]
        A1 --> A2 --> A3
    end

    Orch --> Agents

    subgraph Infra["External Infrastructure (Free Tier)"]
        DB[("Neon PostgreSQL\n+ pgvector")]
        LLM["LLM & Embedding Provider\n(OpenAI / Gemini / Groq Compatible)"]
    end

    Ingest --> DB
    Ingest --> LLM
    A1 --> DB
    A2 --> LLM
    A3 --> LLM
    Meter --> DB
```

---

## 2. Database Schema (PostgreSQL + `pgvector`)

Seluruh data diisolasi secara ketat menggunakan kolom `tenant_id` (*Row-Level Tenant Isolation*).

### Entity Relationship Diagram (ERD)

```mermaid
erDiagram
    TENANTS ||--o{ DOCUMENTS : owns
    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : contains
    TENANTS ||--o{ USAGE_LOGS : generates

    TENANTS {
        uuid id PK
        varchar name
        varchar api_key_hash UK
        boolean is_active
        timestamp created_at
    }

    DOCUMENTS {
        uuid id PK
        uuid tenant_id FK
        varchar filename
        varchar content_type
        int chunk_count
        varchar status
        timestamp created_at
    }

    DOCUMENT_CHUNKS {
        uuid id PK
        uuid document_id FK
        uuid tenant_id FK
        int chunk_index
        text content
        vector embedding
        jsonb metadata
        timestamp created_at
    }

    USAGE_LOGS {
        uuid id PK
        uuid tenant_id FK
        varchar endpoint
        varchar model_name
        int prompt_tokens
        int completion_tokens
        int total_tokens
        numeric estimated_cost_usd
        int latency_ms
        timestamp created_at
    }
```

### Core SQL DDL Reference

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE tenants (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(120) NOT NULL,
    api_key_hash VARCHAR(64) NOT NULL UNIQUE, -- SHA-256 hash of API key
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE documents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    filename VARCHAR(255) NOT NULL,
    content_type VARCHAR(100) NOT NULL,
    chunk_count INT NOT NULL DEFAULT 0,
    status VARCHAR(32) NOT NULL DEFAULT 'indexed',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE document_chunks (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    content TEXT NOT NULL,
    embedding VECTOR(1536) NOT NULL, -- Sesuaikan dimensi dengan model embedding
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_chunks_tenant_id ON document_chunks(tenant_id);
CREATE INDEX idx_chunks_embedding_hnsw ON document_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE usage_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    endpoint VARCHAR(100) NOT NULL,
    model_name VARCHAR(100) NOT NULL,
    prompt_tokens INT NOT NULL DEFAULT 0,
    completion_tokens INT NOT NULL DEFAULT 0,
    total_tokens INT NOT NULL DEFAULT 0,
    estimated_cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0.0,
    latency_ms INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_usage_tenant_created ON usage_logs(tenant_id, created_at DESC);
```

---

## 3. Dual-Mode Deployment Strategy (Local Docker vs Vercel Serverless)

| Aspek | Local Development (`docker-compose.yml`) | Production MVP (`vercel.app`) |
| :--- | :--- | :--- |
| **Runtime** | `uvicorn app.main:app --reload` | Vercel Python ASGI (`api/index.py` -> `app`) |
| **Database** | Local PostgreSQL (`pgvector/pgvector:pg16`) | **Neon PostgreSQL** (Free Tier + `pgvector` aktif) |
| **Connection Pooling** | Standard Async SQLAlchemy Pool | `NullPool` (mencegah *exhausted connections* di *serverless*) |
| **Streaming (SSE)** | FastAPI `StreamingResponse` | FastAPI `StreamingResponse` (native di Vercel Python) |
| **Max Execution Time** | Unlimited | 10s–60s (MVP membatasi ukuran file PDF & *chunk* agar selalu selesai < 10 detik) |

---

## 4. Target Directory Structure

```text
documesh-api/
├── docs/
│   ├── 01_ARCHITECTURE_AND_WORKFLOW.md
│   ├── 02_PRD_MVP.md
│   ├── 03_PDD_MASTER.md
│   ├── 04_PDD_FOLLOWUP_LOG.md
│   ├── 05_SHIPPING_AND_VERIFICATION.md
│   └── 06_PORTFOLIO_CASE_STUDY.md
├── api/
│   └── index.py                  # Vercel Serverless entrypoint
├── app/
│   ├── __init__.py
│   ├── main.py                   # FastAPI factory, CORS, Lifespan, Routers
│   ├── core/
│   │   ├── config.py             # Pydantic Settings (.env)
│   │   ├── security.py           # API Key hashing & X-API-Key dependency
│   │   └── exceptions.py         # Custom AppError & JSON error responses
│   ├── db/
│   │   ├── session.py            # AsyncEngine (NullPool for serverless)
│   │   └── models.py             # SQLAlchemy ORM models + pgvector
│   ├── schemas/
│   │   ├── document.py           # Pydantic request/response DTOs
│   │   ├── workflow.py           # Workflow & SSE event schemas
│   │   └── usage.py              # Metering summary schemas
│   ├── repositories/
│   │   ├── tenant_repo.py
│   │   ├── document_repo.py
│   │   └── usage_repo.py
│   ├── services/
│   │   ├── llm_client.py         # Provider-agnostic OpenAI-compatible Async Client
│   │   ├── ingestion_service.py  # PDF/Text extractor + Chunker + Embedder
│   │   ├── agents/
│   │   │   ├── retriever.py      # Agent 1: Vector Search
│   │   │   ├── analyst.py        # Agent 2: Synthesis
│   │   │   └── verifier.py       # Agent 3: Guardrail & Citation
│   │   └── orchestrator.py       # Pipeline coordinator + SSE generator + Metering
│   └── api/
│       └── v1/
│           ├── router.py
│           ├── health.py
│           ├── tenants.py
│           ├── documents.py
│           ├── workflows.py
│           └── usage.py
├── tests/
│   ├── conftest.py
│   ├── test_health.py
│   ├── test_ingestion.py
│   └── test_workflow.py
├── AGENTS.md                     # Antigravity strict coding rules
├── docker-compose.yml
├── requirements.txt
├── vercel.json
└── .env.example
```

---

## 5. Spec-Driven Development Workflow (Antigravity)

1. **Freeze Spec:** Simpan `01_ARCHITECTURE_AND_WORKFLOW.md`, `02_PRD_MVP.md`, dan `AGENTS.md` ke *root* proyek sebelum menulis kode.
2. **Phased PDD Execution:** Eksekusi `03_PDD_MASTER.md` satu fase per satu *chat/session* Antigravity:
   - **Fase 1:** Project Scaffolding, Config, DB Models, & Migration Script.
   - **Fase 2:** LLM Client, Ingestion Service (PDF/Text + Chunker), & Repositories.
   - **Fase 3:** 3-Agent Orchestrator (Retriever → Analyst → Verifier), SSE Streaming, & Token Metering.
   - **Fase 4:** API v1 Endpoints, Automated Tests (`pytest`), & Vercel Serverless Config (`vercel.json`).
3. **Verification Gate:** Setiap fase wajib lulus `pytest` dan *type/lint check* sebelum lanjut.
4. **Ship & Verify:** Deploy ke `vercel.app`, uji seluruh *endpoint* via Swagger UI (`/docs`), dan dokumentasikan hasilnya di `05_SHIPPING_AND_VERIFICATION.md`.
