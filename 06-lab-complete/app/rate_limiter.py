"""
Rate limiting (tiêu chí 7) — sliding window log trên Redis sorted set.

  • Mỗi API key tối đa RATE_LIMIT_PER_MINUTE request trong 60 giây gần nhất
  • Vượt giới hạn → HTTP 429 + header Retry-After
  • State nằm trong Redis: mọi worker / instance dùng chung, restart agent vẫn còn
  • Lua script chạy nguyên tử trên Redis → 2 worker cùng lúc không đếm lố
"""
import time
import uuid

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60

# KEYS[1] = zset của key; ARGV = now_ms, window_ms, limit, member
# Trả về {allowed(1/0), count, retry_after_ms}
_SLIDING_WINDOW = r.register_script("""
local key    = KEYS[1]
local now    = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit  = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry = window
  if oldest[2] then retry = tonumber(oldest[2]) + window - now end
  return {0, count, retry}
end
redis.call('ZADD', key, now, ARGV[4])
redis.call('PEXPIRE', key, window)
return {1, count + 1, 0}
""")


def check_rate_limit(key: str) -> dict:
    """key = ID của API key (đã hash). Vượt giới hạn → raise 429."""
    limit = settings.rate_limit_per_minute
    now_ms = int(time.time() * 1000)
    allowed, count, retry_ms = _SLIDING_WINDOW(
        keys=[f"ratelimit:{key}"],
        args=[now_ms, WINDOW_SECONDS * 1000, limit, f"{now_ms}-{uuid.uuid4().hex[:8]}"],
    )
    if not allowed:
        retry_after = max(1, int(retry_ms) // 1000 + 1)
        raise HTTPException(
            status_code=429,
            detail={"error": "Rate limit exceeded", "limit": limit,
                    "window_seconds": WINDOW_SECONDS, "retry_after_seconds": retry_after},
            headers={"Retry-After": str(retry_after),
                     "X-RateLimit-Limit": str(limit),
                     "X-RateLimit-Remaining": "0"},
        )
    return {"limit": limit, "remaining": max(0, limit - int(count))}
