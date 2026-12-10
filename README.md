# NIGHT WATCH — FastAPI implementation starter

A Python/FastAPI service shaped around the RUET CSE Fest 2K27 NIGHT WATCH API. It exposes `GET /health` and `POST /decide`.

## Run on macOS

```bash
cd night_watch
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open `http://127.0.0.1:8000/health`.

## Run tests

```bash
pytest -q
```

## Important implementation status

This ZIP is a runnable **starter/reference implementation**, not a verified full-score submission. It contains the API, core state model, strict condition evaluator, basic banking pipeline, a subset of feature calculations, and smoke tests. It does **not yet** implement the complete English-to-rule compiler, every keyword-table feature, robust out-of-order buffering/gap timeout semantics, all validation cases, or full internal-transfer ledger semantics. Rules are currently executable only when a `compiled` condition object is supplied; the competition sends English `text`, so those rules will not be evaluated yet. Do not submit this build as complete.

The official specification requires exact processing in sequence order, per-session isolation, idempotent duplicates, all listed features, and exact spoken-rule compilation. Build and test those missing pieces against `Night_Watch_Night_0.json` before deployment.

## API

- `GET /health` → `{"status":"ok"}`
- `POST /decide` → event response or `{ "error": "..." }`

## Suggested next milestones

1. Implement a deterministic parser for the complete rule grammar in `Night_Watch_Rule_Language.pdf` §1.7.
2. Implement every feature in its keyword table, respecting whether the current event counts.
3. Add a per-session sequence coordinator with the configured gap timeout and exact duplicate semantics.
4. Complete bank ledger and analyst-verdict behavior, including internal transfers.
5. Validate every response against the official Night 0 fixture and add concurrency tests.
