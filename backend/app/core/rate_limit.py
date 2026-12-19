import time
from collections import defaultdict
from fastapi import HTTPException, Request, status
import redis

from app.config import get_settings

_mem_buckets: dict[str, list[float]] = defaultdict(list)


def _get_redis():
    try:
        r = redis.Redis.from_url(
            get_settings().REDIS_URL,
            decode_responses=True,
            socket_timeout=0.3,
            socket_connect_timeout=0.3,
        )
        r.ping()
        return r
    except Exception:
        return None


def check_rate_limit(key: str, limit: int, window_seconds: int = 60) -> None:
    if limit <= 0:
        return
    r = _get_redis()
    if r is not None:
        try:
            pipe = r.pipeline()
            pipe.incr(key)
            pipe.expire(key, window_seconds)
            count, _ = pipe.execute()
            if int(count) > limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded ({limit} requests per {window_seconds}s). Please slow down.",
                )
            return
        except HTTPException:
            raise
        except Exception:
            pass

    now = time.monotonic()
    bucket = _mem_buckets[key]
    _mem_buckets[key] = [t for t in bucket if now - t < window_seconds]
    if len(_mem_buckets[key]) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded ({limit} requests per {window_seconds}s).",
        )
    _mem_buckets[key].append(now)


def client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
