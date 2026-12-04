"""Access guard for public deployment: optional API token + daily task budget.

Deploy: copy this file to backend/guard.py, then add to backend/main.py:

    from fastapi import Body, Depends, FastAPI, ...
    from . import db, guard, knowledge, ...

    app = FastAPI(
        ...
        dependencies=[Depends(guard.check_access)],
    )

Configure in .env (all optional; unset = feature disabled):

    XUMU_API_TOKEN=your-long-random-token
    XUMU_DAILY_TASK_LIMIT=20

Notes:
- Token check applies to every /api request. Daily budget applies only to
  POST /api/decision/* (the endpoints that actually consume LLM quota).
- Budget counts task rows created today in Asia/Shanghai time, using the
  same SQLite database as the app (XUMU_DB_PATH is honored via db.connect).
- Unconfigured features are no-ops, so local development and acceptance
  scripts behave exactly as before.
"""

from __future__ import annotations

import hmac
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Header, HTTPException, Request

from . import db

SHANGHAI = timezone(timedelta(hours=8))


def _configured_token() -> str:
    return os.environ.get("XUMU_API_TOKEN", "").strip()


def _daily_limit() -> int:
    try:
        return max(0, int(os.environ.get("XUMU_DAILY_TASK_LIMIT", "0")))
    except ValueError:
        return 0


def check_access(
    request: Request,
    x_api_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> None:
    """Global FastAPI dependency: verify token, then enforce daily task budget."""
    expected = _configured_token()
    if expected:
        supplied = (x_api_token or "").strip()
        if not supplied and authorization:
            scheme, _, value = authorization.partition(" ")
            if scheme.lower() == "bearer":
                supplied = value.strip()
        if not hmac.compare_digest(supplied, expected):
            raise HTTPException(status_code=401, detail="访问令牌缺失或无效")

    if request.method != "POST" or not request.url.path.startswith("/api/decision"):
        return

    limit = _daily_limit()
    if limit <= 0:
        return

    today = datetime.now(SHANGHAI).date().isoformat()
    with db.connect() as conn:
        used = conn.execute(
            "SELECT COUNT(*) FROM decision_tasks WHERE substr(created_at,1,10)=?",
            (today,),
        ).fetchone()[0]
    if used >= limit:
        raise HTTPException(
            status_code=429,
            detail=f"今日智能决策配额已用完（{used}/{limit}），请明天再试或联系管理员",
        )
