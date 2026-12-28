# Lumi — Manual Setup & Run Guide

A step-by-step guide to clone, configure, run, build, and test the **Lumi Local Desktop Assistant** (`Backend/` + `frontend/`) on any machine.

---

## 1. Prerequisites

Install these once before starting:
- **Git**
- **Python 3.12+**
- **Node.js 20+ (LTS)** *(includes `npm`)*

Verify versions in PowerShell:
```powershell
git --version
python --version
node -v
npm -v
```

---

## 2. Clone the Repository

```powershell
git clone https://github.com/KINGTEJAS1018/assignment_deloitte.git
cd assignment_deloitte
```

---

## 3. Start the Backend (Terminal 1)

```powershell
cd Backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
```

Open `Backend\.env` and note the value of **`ASSISTANT_API_TOKEN`** — you will paste it into the Connect screen in step 5.

*(Optional: Leave `AICP_API_KEY` blank to run completely offline with the built-in `mock:echo-mini` model.)*

Start the FastAPI backend server:
```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8000 --reload
```

Verify the backend is healthy:
- Health check: **`http://127.0.0.1:8000/api/v1/health`** (should return `{"status":"ok","api_version":"v1"}`)
- Swagger API docs: **`http://127.0.0.1:8000/docs`** *(click **Authorize** and paste `ASSISTANT_API_TOKEN`)*

> SQLite migrations run automatically up to Alembic **`0012 (head)`** and Lumora seed data loads automatically on first startup.

Leave **Terminal 1** running.

---

## 4. Start the Frontend (Terminal 2)

Open a **new terminal** at the repository root:

```powershell
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** in your browser.

---

## 5. Connect in the Browser

On the **Connect to Lumi** screen:
1. **Backend address:** `http://127.0.0.1:8000`
2. **Access token:** paste the exact `ASSISTANT_API_TOKEN` from `Backend\.env` (no quotes or extra spaces)
3. Click **Connect**.

You will land on **Settings** with a green **`Connected · 127.0.0.1:8000`** pill in the top bar.

---

## 6. Single Production Build (Optional — One Server)

To serve both the built frontend and the backend API from port `8000`:

```powershell
cd frontend
npm run build
```

Then restart/run the backend (Terminal 1) and open **`http://127.0.0.1:8000/`**. No Vite dev server is needed.

> You can also run **`.\start.ps1`** (Windows) or **`./start.sh`** (macOS/Linux) from the repo root to automate steps 3–6 in one command.

---

## 7. Run Tests & Quality Checks

### Backend (offline pytest)
```powershell
cd Backend
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m pytest -q -k "not test_m6_rag_incremental_boundary_citations_contradictions_and_unknown"
```
Expected: **`72 passed, 0 failed`**. *(The single deselected M6 RAG test downloads `sentence-transformers/all-MiniLM-L6-v2` on first run and needs internet access once.)*

### Frontend
```powershell
cd frontend
npm test            # Vitest unit tests
npm run typecheck   # TypeScript strict check
npm run lint        # ESLint
npm run format      # Prettier formatting
npm run build       # Production build -> frontend/dist
npm run check:size  # Enforces <= 1,000 KB raw / 320 KB gzip JS budget
npm run e2e         # Playwright E2E + axe accessibility audit (app must be running)
```

---

## 8. Troubleshooting

| Issue | Fix |
| :--- | :--- |
| `ModuleNotFoundError: No module named 'assistant'` | Set `$env:PYTHONPATH = "src"` inside `Backend/` before running `uvicorn` or `pytest` (or re-run `pip install -e ".[dev]"`). |
| **Token rejected** (amber banner) | Copy `ASSISTANT_API_TOKEN` from `Backend\.env` without quotes or trailing spaces, and restart the backend if you edited `.env`. |
| **Backend not reachable** (red banner) | Confirm Terminal 1 is running on port `8000`, verify `http://127.0.0.1:8000/api/v1/health`, and hard-refresh the browser (`Ctrl + Shift + R`). |
| `.\.venv\Scripts\Activate.ps1` blocked by PowerShell policy | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` or call `.\.venv\Scripts\uvicorn.exe` directly without activating. |
| `npm run e2e` fails with browser missing | Run `npx playwright install chromium` once inside `frontend/`. |
