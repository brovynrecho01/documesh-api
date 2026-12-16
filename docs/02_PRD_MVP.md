# 02 — Product Requirements Document (PRD): DocuMesh API (MVP)

> **Version:** 1.0 (MVP)  
> **Target Release:** Live on `vercel.app`  
> **Primary Interface:** REST API + Server-Sent Events (SSE) + Interactive OpenAPI/Swagger UI (`/docs`)

---

## 1. Executive Summary & Problem Statement

Banyak aplikasi AI berbasis dokumen gagal di tahap produksi karena tiga masalah utama:
1. **Halusinasi tanpa sitasi:** LLM menjawab di luar konteks dokumen internal.
2. **Kebocoran data antar klien:** *Vector database* tidak mengisolasi *tenant* secara ketat.
3. **Biaya tak terkontrol:** Tidak ada pencatatan *token* dan estimasi biaya per *request*.

**DocuMesh API** menyelesaikan ketiga masalah tersebut dalam satu *headless backend* berbasis FastAPI yang menyediakan *document ingestion*, orkestrasi 3 agen AI (*Retriever → Analyst → Verifier*), *streaming* progres *real-time*, dan *token metering* per *API Key*.

---

## 2. Scope Definition (MVP vs V2)

### In-Scope (MVP — Wajib Shipped di `vercel.app`)
- [x] **Tenant Provisioning & Auth:** Endpoint pembuatan *tenant* + *API Key* (disimpan sebagai SHA-256 hash) dan autentikasi via header `X-API-Key`.
- [x] **Document Ingestion:** Upload teks mentah (`.txt` / `.md` / JSON *payload*) dan file `.pdf` (maksimal 2MB untuk batas *serverless*), *chunking* dengan *overlap*, *embedding*, dan penyimpanan ke `pgvector`.
- [x] **Multi-Agent Workflow (JSON & SSE):** Pipeline 3 agen (*Retriever → Analyst → Verifier*) dengan sitasi sumber wajib dan skor kepercayaan (*grounding status*).
- [x] **Token Metering & Usage Summary:** Pencatatan *prompt/completion tokens*, estimasi biaya USD, dan latensi per *request*, serta *endpoint* ringkasan pemakaian per *tenant*.
- [x] **Mock/Demo Mode Fallback:** Opsi `LLM_PROVIDER=mock` untuk menjalankan *automated test* (`pytest`) tanpa membakar kuota API LLM.

### Out-of-Scope (V2 — Ditunda Setelah MVP Live)
- [ ] OCR untuk PDF hasil *scan* gambar (MVP hanya mendukung PDF berbasis teks).
- [ ] Background queue eksternal untuk dokumen > 50 halaman.
- [ ] Web Dashboard UI terpisah (MVP menggunakan Swagger UI bawaan FastAPI di `/docs` sebagai *interactive playground*).

---

## 3. Functional Requirements & API Contract

Semua *endpoint* bisnis berada di bawah prefix `/v1` dan wajib menyertakan header:
`X-API-Key: dm_live_<random_token>` (kecuali `/health` dan `POST /v1/tenants`).

### 3.1 Health Check
- **Endpoint:** `GET /health`
- **Auth:** Public
- **Response `200 OK`:**
```json
{
  "status": "ok",
  "service": "documesh-api",
  "database": "connected",
  "version": "1.0.0"
}
```

### 3.2 Create Tenant & Issue API Key (Bootstrap)
- **Endpoint:** `POST /v1/tenants`
- **Auth:** Header `X-Admin-Secret` (diatur di `.env`)
- **Request:**
```json
{
  "name": "Acme Legal Corp"
}
```
- **Response `201 Created`:**
```json
{
  "tenant_id": "550e8400-e29b-41d4-a716-446655440000",
  "name": "Acme Legal Corp",
  "api_key": "dm_live_9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c",
  "warning": "Store this API key securely. It will not be shown again."
}
```

### 3.3 Ingest Document (Multipart File atau Raw Text)
- **Endpoint:** `POST /v1/documents/ingest`
- **Auth:** `X-API-Key`
- **Request (JSON Raw Text — `Content-Type: application/json`):**
```json
{
  "filename": "sop_refund_2026.md",
  "content": "Kebijakan pengembalian dana berlaku maksimal 14 hari kerja..."
}
```
*(Catatan: Juga sediakan `POST /v1/documents/upload` untuk `multipart/form-data` file `.pdf`/`.txt`/`.md` maksimal 2MB).*
- **Response `201 Created`:**
```json
{
  "document_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "filename": "sop_refund_2026.md",
  "chunk_count": 4,
  "status": "indexed"
}
```

### 3.4 List & Delete Documents
- **Endpoint:** `GET /v1/documents` → Mengembalikan daftar dokumen milik `tenant_id` yang terautentikasi.
- **Endpoint:** `DELETE /v1/documents/{document_id}` → Menghapus dokumen beserta seluruh *chunks*-nya (hanya jika milik `tenant_id` tersebut; jika bukan, kembalikan `404`).

### 3.5 Run Multi-Agent Workflow (Standard JSON)
- **Endpoint:** `POST /v1/workflows/run`
- **Auth:** `X-API-Key`
- **Request:**
```json
{
  "query": "Berapa hari batas maksimal pengembalian dana?",
  "top_k": 5,
  "stream": false
}
```
- **Response `200 OK`:**
```json
{
  "answer": "Batas maksimal pengembalian dana adalah 14 hari kerja sejak tanggal transaksi [Doc: sop_refund_2026.md, Chunk #0].",
  "verified": true,
  "verification_notes": "All claims are directly supported by retrieved context.",
  "citations": [
    {
      "document_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
      "filename": "sop_refund_2026.md",
      "chunk_index": 0,
      "similarity_score": 0.8921,
      "excerpt": "Kebijakan pengembalian dana berlaku maksimal 14 hari kerja..."
    }
  ],
  "agent_trace": [
    { "agent": "retriever", "status": "completed", "chunks_found": 3, "latency_ms": 120 },
    { "agent": "analyst", "status": "completed", "latency_ms": 840 },
    { "agent": "verifier", "status": "completed", "latency_ms": 510 }
  ],
  "usage": {
    "prompt_tokens": 620,
    "completion_tokens": 115,
    "total_tokens": 735,
    "estimated_cost_usd": 0.000245
  }
}
```

### 3.6 Run Multi-Agent Workflow (Streaming SSE)
- Jika `"stream": true` dikirim ke `POST /v1/workflows/run`, respons menggunakan `Content-Type: text/event-stream` dengan urutan *event*:
  1. `event: agent_step` → `{"agent": "retriever", "status": "started"}`
  2. `event: agent_step` → `{"agent": "retriever", "status": "completed", "chunks_found": 3}`
  3. `event: agent_step` → `{"agent": "analyst", "status": "started"}`
  4. `event: agent_step` → `{"agent": "verifier", "status": "started"}`
  5. `event: final_result` → Payload JSON lengkap (sama seperti skema 3.5)
  6. `event: done` → `{"status": "finished"}`

### 3.7 Usage & Cost Metering Summary
- **Endpoint:** `GET /v1/usage/summary`
- **Auth:** `X-API-Key`
- **Response `200 OK`:**
```json
{
  "tenant_id": "550e8400-e29b-41d4-a716-446655440000",
  "total_requests": 12,
  "total_prompt_tokens": 7400,
  "total_completion_tokens": 1350,
  "total_tokens": 8750,
  "total_estimated_cost_usd": 0.002915
}
```

---

## 4. Standardized Error Responses

Seluruh *error* wajib mengikuti format JSON konsisten:
```json
{
  "error": {
    "code": "INVALID_API_KEY",
    "message": "The provided X-API-Key is missing or invalid."
  }
}
```

| HTTP Status | Error Code | Kondisi |
| :--- | :--- | :--- |
| `400` | `BAD_REQUEST` | File kosong, format tidak didukung, atau ukuran > 2MB. |
| `401` | `INVALID_API_KEY` | Header `X-API-Key` tidak ada atau tidak cocok di DB. |
| `403` | `FORBIDDEN` | `X-Admin-Secret` salah saat membuat *tenant*. |
| `404` | `NOT_FOUND` | `document_id` tidak ditemukan atau milik *tenant* lain. |
| `422` | `VALIDATION_ERROR` | Payload tidak sesuai skema Pydantic. |
| `502` | `LLM_PROVIDER_ERROR` | Kegagalan koneksi atau *timeout* ke API LLM eksternal. |

---

## 5. Non-Functional Requirements & Acceptance Criteria

1. **Strict Tenant Isolation:** Pengujian otomatis wajib membuktikan bahwa *query* dari Tenant B **tidak pernah** mengembalikan *chunk* milik Tenant A.
2. **Zero-Hallucination Guardrail:** Jika *Retriever* tidak menemukan *chunk* relevan (atau *score* di bawah *threshold*), *Orchestrator* wajib mengembalikan jawaban jujur bahwa informasi tidak ditemukan di dokumen, bukan mengarang jawaban.
3. **Serverless Readiness:** Aplikasi wajib bisa dijalankan di lokal via `uvicorn` maupun di Vercel via `api/index.py` tanpa *error* koneksi *database*.
4. **Test Coverage:** Minimal tersedia *automated test* (`pytest`) untuk: Health check, Tenant Auth isolation, Document Ingestion + Chunking, dan 3-Agent Workflow (menggunakan `LLM_PROVIDER=mock`).
