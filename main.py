import os
from fastapi import FastAPI, HTTPException, Request, Response, status
import redis.asyncio as redis

app = FastAPI(title="FastAPI Redis Rate Limiter")

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
redis_client = redis.from_url(REDIS_URL, decode_responses=True)

RATE_LIMIT_LUA = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
end
local ttl = redis.call("TTL", KEYS[1])
return {current, ttl}
"""


async def check_rate_limit(
    request: Request,
    response: Response,
    max_requests: int = 5,
    window_seconds: int = 60,
) -> None:
    client_ip = request.client.host if request.client else "unknown"
    key = f"rate_limit:{request.url.path}:{client_ip}"

    try:
        current_count, ttl = await redis_client.eval(
            RATE_LIMIT_LUA, 1, key, window_seconds
        )
    except redis.RedisError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Rate limiter storage unavailable",
        ) from exc

    remaining = max(0, max_requests - int(current_count))
    response.headers["X-RateLimit-Limit"] = str(max_requests)
    response.headers["X-RateLimit-Remaining"] = str(remaining)

    if int(current_count) > max_requests:
        retry_after = max(1, int(ttl))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Try again in {retry_after} seconds.",
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(max_requests),
                "X-RateLimit-Remaining": "0",
            },
        )


@app.get("/api/data")
async def get_protected_data(request: Request, response: Response):
    await check_rate_limit(request, response, max_requests=5, window_seconds=60)
    return {"status": "ok", "message": "Request allowed within rate limit."}
