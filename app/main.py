
from __future__ import annotations

from threading import RLock

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from .engine import Night, process_event, validate_event


# Initialize FastAPI
app = FastAPI(
    title="NIGHT WATCH",
    description="Real-Time Banking Fraud Detection Engine",
    version="1.0.0"
)


# CORS Configuration (Development)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Session storage
_nights: dict[str, Night] = {}
_global_lock = RLock()


# Home endpoint
@app.get("/")
def home():
    return {
        "message": "NIGHT WATCH API is running",
        "status": "online",
        "documentation": "/docs",
        "health": "/health"
    }


# Health check endpoint
@app.get("/health")
def health():
    return {"status": "ok"}


# Decision endpoint
@app.post(
    "/decide",
    summary="Process Banking Events",
    description="Submit banking events for fraud detection.",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "additionalProperties": True
                    },
                    "example": {
                        "session_id": "test-001",
                        "seq": 1,
                        "type": "SESSION_START",
                        "ts": "2026-12-10T18:00:00+06:00",
                        "received_at": "2026-12-10T18:00:00+06:00",
                        "config": {
                            "night_start": "2026-12-10T18:00:00+06:00",
                            "night_end": "2026-12-10T22:00:00+06:00",
                            "hold_capacity_per_hour": 5,
                            "gap_timeout_ms": 1500,
                            "accounts": [
                                {
                                    "account_id": "A-1",
                                    "customer_id": "C-1",
                                    "balance": 50000
                                }
                            ],
                            "rules": {
                                "version": "v1",
                                "default": {
                                    "decision": "APPROVE",
                                    "reason": "NONE"
                                },
                                "rules": []
                            }
                        }
                    }
                }
            }
        }
    }
)
async def decide(request: Request):

    # Step 1: Read JSON request
    try:
        body = await request.json()

    except (ValueError, UnicodeDecodeError):
        return JSONResponse(
            content={"error": "MALFORMED_JSON"},
            status_code=400
        )

    # Step 2: Check JSON format
    if not isinstance(body, dict):
        return JSONResponse(
            content={"error": "MALFORMED_JSON"},
            status_code=400
        )

    # Step 3: Validate event type
    if "type" in body and body["type"] is not None:
        if not isinstance(body["type"], str):
            return JSONResponse(
                content={"error": "INVALID_FIELD"},
                status_code=400
            )

    # Step 4: Validate event
    err = validate_event(body)

    if err:
        return JSONResponse(
            content={"error": err},
            status_code=400
        )

    sid = body["session_id"]
    seq = body["seq"]

    # Step 5: Session management
    with _global_lock:

        if body["type"] == "SESSION_START":

            if sid in _nights:
                existing_night = _nights[sid]

                with existing_night.lock:
                    old = existing_night.responses.get(seq)

                    if old is not None:
                        if existing_night.payloads[seq] == body:
                            return JSONResponse(content=old)

                        return JSONResponse(
                            content={"error": "PAYLOAD_MISMATCH"},
                            status_code=409
                        )

                return JSONResponse(
                    content={"error": "PAYLOAD_MISMATCH"},
                    status_code=409
                )

            # Validate session configuration
            if not isinstance(body.get("config"), dict):
                return JSONResponse(
                    content={"error": "INVALID_FIELD"},
                    status_code=400
                )

            config = body["config"]

            if not isinstance(config.get("accounts", []), list):
                return JSONResponse(
                    content={"error": "INVALID_FIELD"},
                    status_code=400
                )

            if not isinstance(config.get("rules", {}), dict):
                return JSONResponse(
                    content={"error": "INVALID_FIELD"},
                    status_code=400
                )

            # Create new session
            try:
                night = Night.from_start(body)

            except (KeyError, TypeError, ValueError, AttributeError):
                return JSONResponse(
                    content={"error": "INVALID_FIELD"},
                    status_code=400
                )

            # Session acknowledgement
            response = {
                "decision": "ACK",
                "reason_codes": ["NONE"],
                "matched_rules": [],
                "actions": []
            }

            night.store(body, response)
            night.max_seq = seq
            _nights[sid] = night

            return JSONResponse(
                content=response,
                status_code=200
            )

        # Find existing session
        night = _nights.get(sid)

    # Step 6: Unknown session handling
    if night is None:
        return JSONResponse(
            content={"error": "UNKNOWN_SESSION"},
            status_code=400
        )

    # Step 7: Process event safely
    with night.lock:

        # Duplicate request handling
        if seq in night.responses:

            if night.payloads[seq] == body:
                return JSONResponse(
                    content=night.responses[seq],
                    status_code=200
                )

            return JSONResponse(
                content={"error": "PAYLOAD_MISMATCH"},
                status_code=409
            )

        # Check stale sequence
        if seq <= night.max_seq:
            return JSONResponse(
                content={"error": "STALE_SEQ"},
                status_code=409
            )

        # Process banking event
        response = process_event(night, body)

        # Save response for duplicate handling
        night.store(body, response)

        # Update sequence number
        night.max_seq = max(night.max_seq, seq)

        return JSONResponse(
            content=response,
            status_code=200
        )
