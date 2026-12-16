# AGENTS.md — Strict Engineering Guardrails (DocuMesh API)

> **Instruksi untuk AI Coding Agent (Antigravity):**
> Baca file ini bersama `docs/01_ARCHITECTURE_AND_WORKFLOW.md` dan `docs/02_PRD_MVP.md` sebelum menulis atau mengubah kode apa pun. Seluruh aturan di bawah ini bersifat **WAJIB**.

## 1. Tech Stack & 100% Free-Tier Constraints
- **Language & Framework:** Python 3.11+, FastAPI, Pydantic v2, Pydantic Settings.
- **Database:** PostgreSQL + `pgvector` (Neon Free Tier) via `SQLAlchemy 2.0` (Async) + `asyncpg`.
- **Vector Dimension:** Wajib **`VECTOR(768)`** (menyesuaikan `gemini-embedding-001` dengan `output_dimensionality=768`).
- **LLM & Embedding SDK:** Gunakan SDK resmi terbaru **`google-genai`** (`from google import genai`).
  - Default Chat Model: `gemini-2.5-flash` (atau baca dari `env`: `GEMINI_CHAT_MODEL`).
  - Default Embedding Model: `gemini-embedding-001` (dimensi `768`).
  - **Mock Mode:** Wajib mendukung `LLM_PROVIDER=mock` agar seluruh `pytest` berjalan deterministik tanpa memanggil API eksternal.
- **Deployment Target:** Vercel Serverless Python ASGI (`api/index.py`).
  - Wajib gunakan `NullPool` pada `create_async_engine` saat `APP_ENV=production` agar tidak terjadi *connection exhaustion* di Neon/Serverless.

## 2. Architectural & Coding Standards
- **Layered Architecture (Strict Separation):**
  - `app/api/v1/` hanya mengurus HTTP request/response, validasi Pydantic, dan *dependency injection*. **Dilarang** menaruh query SQL atau logika bisnis langsung di router.
  - `app/services/` mengurus logika bisnis, *chunking*, orkestrasi 3 agen, dan *token metering*.
  - `app/repositories/` mengurus seluruh interaksi database (SQLAlchemy).
- **Strict Tenant Isolation:** Setiap query ke `documents`, `document_chunks`, dan `usage_logs` **WAJIB** memfilter berdasarkan `tenant_id` yang berasal dari `X-API-Key` terautentikasi.
- **No Placeholders:** Dilarang keras meninggalkan `# TODO`, `pass`, atau implementasi setengah jadi.
- **Error Handling:** Semua *error* bisnis wajib melempar `AppError` (dari `app/core/exceptions.py`) agar menghasilkan format JSON terstandarisasi sesuai `docs/02_PRD_MVP.md`.
- **Type Safety:** Gunakan *Python type hints* lengkap di seluruh fungsi, parameter, dan *return value*.

## 3. Verification Protocol
- Setelah menyelesaikan setiap fase di `docs/03_PDD_MASTER.md`, jalankan perintah verifikasi di terminal (seperti `pytest` atau *import check*).
- Jangan lanjut ke fase berikutnya jika masih ada *test* yang gagal atau *syntax/import error*.
