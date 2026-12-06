# MemoraX

**A safe, time-aware memory layer for AI.**

AI agents often overwrite old facts when they hear something new — even if the source is an unverified chat message, applies to a different environment (like Staging vs. Production), or breaks other connected systems. **MemoraX** checks every new fact before saving it, separates environments, tracks when things changed in the real world vs. when the AI learned them, and lets you undo mistakes without deleting history.

---

## ⭐ Key Highlights

* **Rumors don't overwrite truth:** Weak or unverified claims go to **Quarantine** for human review instead of corrupting active facts.
* **Two Clocks (Bitemporal History):** Remembers both **when a fact was true in real life** and **when the AI learned it** — great for retroactive audits.
* **Safe Undo (Rollback):** Undoes bad updates cleanly while keeping a permanent, tamper-proof audit log.
* **Impact Preview Before Saving:** Shows which connected systems depend on a fact *before* you commit a change.
* **AI Extraction stays read-only:** Gemini helps turn messy text into structured facts, while deterministic rules decide what actually gets saved.

---

## ✨ Features

* **Dashboard:** Plain-English overview, quick navigation, live database counts, recent activity, and items waiting for review.
* **Claim Workspace:** Paste notes for optional Gemini AI extraction, preview the outcome safely (dry run), and save verified facts.
* **Memory Explorer:** Browse stored facts, versions, proof records, history, and dependency links.
* **Impact Simulator:** Interactive dependency graph showing what else might break before changing a fact.
* **Bitemporal Timeline:** Visual two-clock chart + time-travel search across any pair of real-world and knowledge dates.
* **Trust Ledger:** Proof breakdown that spots repeated/forwarded rumors (`CORRELATED`) vs. truly independent evidence.
* **Quarantine Review:** Approve (`PROMOTE`) or reject (`DISMISS`) held claims with full audit notes.
* **Event History & Undo:** Complete append-only change log with one-click dry-run and safe rollback.

---

## 🛠️ Technologies Used

* **Backend:** Python 3.11+, FastAPI, Uvicorn, Pydantic v2, NetworkX
* **Database:** PostgreSQL 18 (`psycopg3` + `psycopg-pool`), plus an optional In-Memory mode
* **AI Extraction:** Google Gemini (`google-genai`, `gemini-3.5-flash-lite`)
* **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, React Router, Axios, `@xyflow/react`
* **Testing:** Pytest

---

## 🚀 Steps to Run

### 1. Set Up `.env`
Copy `.env.example` to `.env` in `D:\MemoraX` and fill in your local values:
```env
REPOSITORY_BACKEND=postgres
DATABASE_URL=postgresql://memorax_app:<YOUR_PASSWORD>@localhost:5432/memorax
GEMINI_API_KEY=<YOUR_GEMINI_API_KEY>
GEMINI_MODEL=gemini-3.5-flash-lite
```
*(No PostgreSQL? Set `REPOSITORY_BACKEND=in_memory` and `DEMO_MODE_ENABLED=true` to run without a database.)*

### 2. Install Dependencies
```powershell
# Backend (inside D:\MemoraX)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Frontend
cd D:\MemoraX\frontend
npm install
```

### 3. Prepare PostgreSQL & Load Sample Data *(skip if using `in_memory`)*
In pgAdmin (on database `memorax` as `postgres`), enable `uuid-ossp` once:
```sql
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
```
Then run migrations and seed the built-in **NovaPay** sample scenario:
```powershell
cd D:\MemoraX
.\.venv\Scripts\python.exe -m app.db.migrate
$env:EVALUATOR_SEED_ALLOWED='true'; .\.venv\Scripts\python.exe -m app.db.seed_evaluator
```

### 4. Start the Backend (Terminal 1)
```powershell
cd D:\MemoraX
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 5. Start the Frontend (Terminal 2)
```powershell
cd D:\MemoraX\frontend
npm run dev
```

### 6. Open the App
* **Web App:** `http://127.0.0.1:5173/`
* **API Docs (Swagger):** `http://127.0.0.1:8000/docs`
