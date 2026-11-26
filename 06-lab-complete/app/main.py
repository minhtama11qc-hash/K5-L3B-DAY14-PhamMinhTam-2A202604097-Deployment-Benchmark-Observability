"""
Production AI Agent — Part 6 Final Project

Chạy:   uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2
Chấm:   python check_production_ready.py

Luồng /ask:  X-API-Key (401) → rate limit Redis (429) → budget Redis (402) → LLM → ghi chi phí
"""
import json
import logging
import sys
import time
import traceback
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import redis
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.auth import key_id, verify_api_key
from app.config import settings
from app.cost_guard import check_budget, estimate_tokens, record_cost
from app.rate_limiter import check_rate_limit
from app.redis_client import r, redis_healthy
from utils.mock_llm import ask as llm_ask


# ─────────────────────────────────────────────────────────
# Structured logging (tiêu chí 10): mỗi dòng log = 1 JSON object
# ─────────────────────────────────────────────────────────
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "lvl": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exc"] = "".join(traceback.format_exception(*record.exc_info))
        return json.dumps(entry, ensure_ascii=False, default=str)


def _setup_logger() -> logging.Logger:
    log = logging.getLogger("agent")
    log.setLevel(settings.log_level)
    log.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    log.addHandler(handler)
    log.propagate = False          # không lẫn vào format của root/uvicorn
    return log


logger = _setup_logger()


def log_event(event: str, level: int = logging.INFO, **fields):
    logger.log(level, event, extra={"fields": fields})


# ─────────────────────────────────────────────────────────
# Lifespan + graceful shutdown (tiêu chí 11)
#   uvicorn bắt SIGTERM: ngừng nhận kết nối mới, chờ request đang chạy xong,
#   rồi chạy phần sau `yield` → dọn dẹp → thoát exit code 0.
#   KHÔNG tự signal.signal(SIGTERM) để khỏi đè handler của uvicorn.
# ─────────────────────────────────────────────────────────
_is_ready = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _is_ready
    log_event("startup", env=settings.environment, version=settings.app_version,
              redis_ok=redis_healthy(), rate_limit_per_minute=settings.rate_limit_per_minute)
    _is_ready = True
    yield
    _is_ready = False              # /ready → 503 trong lúc tắt
    log_event("shutdown_started")
    try:
        r.close()
    except Exception:              # noqa: BLE001 — đang tắt, không để lỗi dọn dẹp chặn exit
        pass
    log_event("shutdown_complete")


app = FastAPI(title="Production AI Agent", version=settings.app_version, lifespan=lifespan,
              docs_url=None if settings.environment == "production" else "/docs",
              redoc_url=None)


# ─────────────────────────────────────────────────────────
# Middleware: log mỗi request (không log API key / nội dung câu hỏi)
# ─────────────────────────────────────────────────────────
@app.middleware("http")
async def access_log(request: Request, call_next):
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        log_event("request", method=request.method, path=request.url.path, status=status,
                  ms=round((time.perf_counter() - start) * 1000, 1))


# ─────────────────────────────────────────────────────────
# Xử lý lỗi: mã lỗi rõ ràng, KHÔNG lộ stack trace cho client
# ─────────────────────────────────────────────────────────
@app.exception_handler(redis.RedisError)
async def redis_error_handler(request: Request, exc: redis.RedisError):
    log_event("redis_error", logging.ERROR, path=request.url.path, error=type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "State store unavailable, retry later"},
                        headers={"Retry-After": "5"})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    logger.error("unhandled_error", exc_info=exc, extra={"fields": {"path": request.url.path}})
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# ─────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────
class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    user_id: str | None = Field(default=None, max_length=128)


@app.get("/")
def root():
    return {"app": "Production AI Agent", "version": settings.app_version,
            "environment": settings.environment}


@app.get("/health")
def health():
    """Liveness (tiêu chí 4): luôn 200 khi process còn chạy — không phụ thuộc Redis."""
    return {"status": "ok", "version": settings.app_version,
            "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/ready")
def ready():
    """Readiness (tiêu chí 5): 503 khi đang tắt hoặc Redis không kết nối được."""
    if not _is_ready:
        raise HTTPException(status_code=503, detail="Shutting down / not started")
    if not redis_healthy():
        raise HTTPException(status_code=503, detail="Redis not reachable")
    return {"ready": True, "redis": "ok"}


@app.post("/ask")
def ask(body: AskRequest, api_key: str = Depends(verify_api_key)):
    kid = key_id(api_key)
    rate = check_rate_limit(kid)            # 429 (tiêu chí 7)
    check_budget()                          # 402 (tiêu chí 8) — TRƯỚC khi tốn tiền gọi LLM

    started = time.perf_counter()
    answer = llm_ask(body.question)
    llm_ms = round((time.perf_counter() - started) * 1000, 1)

    in_tok, out_tok = estimate_tokens(body.question), estimate_tokens(answer)
    cost = record_cost(in_tok, out_tok)
    log_event("llm_call", key_id=kid, user_id=body.user_id, input_tokens=in_tok,
              output_tokens=out_tok, cost_usd=cost, llm_ms=llm_ms)

    return {
        "question": body.question,
        "answer": answer,
        "usage": {"input_tokens": in_tok, "output_tokens": out_tok, "cost_usd": cost,
                  "requests_remaining": rate["remaining"]},
    }
