import asyncio
import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
import redis.asyncio as aioredis

from app.config import get_settings
from app.core.security import COOKIE_NAME, decode_access_token
from app.db import SessionLocal
from app.models import Submission

router = APIRouter(tags=["ws"])


@router.websocket("/ws/submissions/{submission_id}")
async def submission_status_ws(websocket: WebSocket, submission_id: str, token: str | None = None):
    raw_token = token or websocket.cookies.get(COOKIE_NAME)
    if not raw_token:
        await websocket.close(code=4401)
        return

    try:
        payload = decode_access_token(raw_token)
    except Exception:
        await websocket.close(code=4401)
        return

    user_id = payload.get("sub")
    role = payload.get("role")

    db = SessionLocal()
    try:
        sub = db.get(Submission, submission_id)
        if not sub or (role == "student" and sub.student_id != user_id):
            await websocket.close(code=4403)
            return
        initial = {
            "submission_id": sub.id,
            "problem_id": sub.problem_id,
            "status": sub.status,
            "verdict": sub.verdict,
            "passed_count": sub.passed_count,
            "total_count": sub.total_count,
            "max_time_ms": sub.max_time_ms,
            "max_memory_kb": sub.max_memory_kb,
        }
    finally:
        db.close()

    await websocket.accept()
    await websocket.send_json(initial)
    if initial["status"] in ("finished", "internal_error"):
        await websocket.close()
        return

    settings = get_settings()
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    pubsub = r.pubsub()
    await pubsub.subscribe(f"submission_events:{submission_id}")
    try:
        while True:
            try:
                msg = await asyncio.wait_for(pubsub.get_message(ignore_subscribe_messages=True), timeout=1.0)
            except asyncio.TimeoutError:
                msg = None
            if msg and msg.get("data"):
                data = json.loads(msg["data"])
                await websocket.send_json(data)
                if data.get("status") in ("finished", "internal_error"):
                    break
            else:
                # Fallback DB poll in case event was missed before subscribe
                db = SessionLocal()
                try:
                    cur = db.get(Submission, submission_id)
                    if cur and cur.status in ("finished", "internal_error"):
                        await websocket.send_json(
                            {
                                "submission_id": cur.id,
                                "problem_id": cur.problem_id,
                                "status": cur.status,
                                "verdict": cur.verdict,
                                "passed_count": cur.passed_count,
                                "total_count": cur.total_count,
                                "max_time_ms": cur.max_time_ms,
                                "max_memory_kb": cur.max_memory_kb,
                            }
                        )
                        break
                finally:
                    db.close()
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe(f"submission_events:{submission_id}")
        await pubsub.close()
        await r.close()
