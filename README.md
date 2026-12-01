# contract-analysis — AEGIS AI Cloud Contract Intelligence

**Understand Every Clause. Verify Every Insight.**

AEGIS AI is a cloud-native, evidence-grounded contract intelligence platform built for legal, procurement, HR, and research teams—designed to run within **zero-cost free-tier quotas** without local GPU/LLM weights, PyTorch, or Docker dependencies.

---

## Architecture Overview

| Layer | Technology | Target Hosting |
|---|---|---|
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, TanStack Query, Zustand, Recharts, PDF.js | Vercel (Hobby Free) |
| **Backend API** | Python 3.11+, FastAPI, Pydantic v2, Rank-BM25, pypdf, python-docx, ReportLab | Render (Free Web Service) |
| **Database, Auth & Storage** | Managed PostgreSQL + RLS, Supabase Auth, Private Storage Buckets | Supabase (Free Tier) |
| **AI Inference** | Groq Cloud API (`openai/gpt-oss-120b` primary reasoning, `openai/gpt-oss-20b` fast extraction, configurable verifier) | Groq Cloud |
| **Research & Evaluation** | Python evaluation metrics, synthetic benchmark fixtures, Colab notebook | Google Colab / Kaggle |

### Key Capabilities
- **Resumable Cloud Job Pipeline**: Multi-stage analysis (`validating` → `extracting_text` → `indexing` → `extracting_entities` → `analyzing_clauses` → `analyzing_risks` → `extracting_obligations` → `checking_contradictions` → `verifying_evidence` → `generating_summary`) persisted in PostgreSQL with atomic job claiming, leases, idempotency keys, and safe pause/resume across free-tier sleeps.
- **Evidence Verification & Anti-Hallucination**: Quotes and `chunk_id` citations are verified against stored chunks (`verify_and_resolve_evidence`), checked deterministically for numbers/dates/negations, and cross-checked with a verification pass.
- **CUAD 41 + Extended Categories**: Structured clause extraction mapped to the 41 Atticus CUAD categories alongside extended commercial categories (`ext_*`).
- **Transparent Risk Heuristic**: Deterministic weighted risk indicator (`0–100`) that explicitly refuses to emit a reassuring score (`Incomplete / Unscored`) on scanned/OCR-required or low-coverage documents.
- **Research Foundation & Benchmarks**: See [`docs/RESEARCH_FOUNDATION.md`](docs/RESEARCH_FOUNDATION.md) and [`research/notebooks/aegis_colab_research_experiments.ipynb`](research/notebooks/aegis_colab_research_experiments.ipynb).

---

## Repository Structure

```text
├── .github/workflows/ci.yml   # Ruff, Pytest, pip check, tsc, Vite build, secret scan
├── backend/                   # FastAPI application, AI orchestration, retrieval, tests
├── docs/                      # Scientific research foundation documentation
├── frontend/                  # React + TypeScript + Vite SPA (Vercel-ready)
├── research/                  # Evaluation metrics, runner, and Colab notebook
├── sample_contracts/          # 5 synthetic contracts + expected_annotations.json
├── supabase/                  # SQL migrations (28 tables + RLS + atomic job RPC) & seed
└── render.yaml                # Render Blueprint for single-worker FastAPI deployment
```

---

## Local Development Setup

### 1. Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Fill GROQ_API_KEY, SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SERVICE_ROLE_KEY
uvicorn app.main:app --reload --port 8000
```

Run backend checks & tests:
```bash
ruff check app ai_engine tests
pytest -v
```

### 2. Frontend
```bash
cd frontend
npm install
cp .env.example .env
# Fill VITE_API_BASE_URL=http://localhost:8000, VITE_SUPABASE_URL, VITE_SUPABASE_ANON_KEY
npm run lint
npm run build
npm run dev
```

---

## Cloud Deployment Guide (Free Tier)

### Step 1: Supabase (Database, Auth & Private Storage)
1. Create a free project on [Supabase](https://supabase.com/).
2. Open the **SQL Editor** and run in order:
   1. `supabase/migrations/001_initial_schema.sql`
   2. `supabase/migrations/002_atomic_job_claim.sql`
   3. `supabase/seed/001_default_playbooks.sql`
3. In **Authentication → URL Configuration**, add your local (`http://localhost:5173`) and Vercel production URLs to **Site URL** / **Redirect URLs**.
4. Copy your `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `SUPABASE_SERVICE_ROLE_KEY` from **Project Settings → API**.

### Step 2: Render (Backend API)
1. Connect your GitHub repository in [Render](https://render.com/) using **New → Blueprint** (uses `render.yaml`) or **New → Web Service** (`rootDir: backend`).
2. Set the secret environment variables in Render (`sync: false` in `render.yaml`):
   - `GROQ_API_KEY`
   - `SUPABASE_URL`
   - `SUPABASE_ANON_KEY`
   - `SUPABASE_SERVICE_ROLE_KEY`
   - `ALLOWED_ORIGINS` (set to your Vercel frontend URL, e.g. `https://your-app.vercel.app`)
3. Verify `https://<your-render-service>.onrender.com/health` returns healthy JSON without leaking secrets.

### Step 3: Vercel (Frontend SPA)
1. Import the GitHub repository in [Vercel](https://vercel.com/).
2. Set **Root Directory** to `frontend` (Framework Preset: `Vite`, Build Command: `npm run build`, Output Directory: `dist`). `frontend/vercel.json` handles SPA routing rewrites.
3. Add Environment Variables:
   - `VITE_APP_NAME=AEGIS AI`
   - `VITE_API_BASE_URL=https://<your-render-service>.onrender.com`
   - `VITE_SUPABASE_URL=<your-supabase-url>`
   - `VITE_SUPABASE_ANON_KEY=<your-supabase-anon-key>`
4. Deploy and update `ALLOWED_ORIGINS` on Render and Redirect URLs on Supabase with the final Vercel domain.
