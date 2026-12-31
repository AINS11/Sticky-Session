from contextlib import asynccontextmanager
import json, os, secrets

from fastapi import Cookie, FastAPI, HTTPException, Request, Response
from dotenv import load_dotenv
from pydantic import BaseModel
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

load_dotenv()

pg_pool : ConnectionPool | None = None

# STATEFUL: Lives ONLY inside this Python process's own RAM
LOCAL_SESSIONS : dict[str,dict] = {}

@asynccontextmanager
async def lifespan(app: FastAPI):
    global pg_pool
    database_url = os.getenv("DATABASE")
    if not database_url:
        raise RuntimeError("DATABASE environment variable is required")
    pg_pool = ConnectionPool(conninfo=database_url, min_size=1, max_size=5, open=True)
    try:
        yield
    finally:
        pg_pool.close()

app = FastAPI(lifespan=lifespan)

class LoginRequest(BaseModel):
    email:str

def _who_am_i(request: Request) -> dict:
    port = request.scope.get("server",("?","?"))[1]
    return {
        "server": os.getenv("SERVER_NAME", f"PORT {port}"),
        "pid": os.getpid(),
    }

@app.post("/login")
def login(payload: LoginRequest, response: Response, request: Request):
    assert pg_pool is not None
    with pg_pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            emp = cur.execute(
                "SELECT emp_id, first_name, last_name, email FROM employee WHERE email = %s;",
                (payload.email,),
            ).fetchone()

    if not emp:
        raise HTTPException(status_code=401, detail="Invalid email")

    # Save session ONLY in this process's local RAM dict
    session_id = secrets.token_urlsafe(24)
    LOCAL_SESSIONS[session_id] = {
        "emp_id": emp["emp_id"],
        "email": emp["email"],
        "name": f"{emp['first_name']} {emp['last_name']}",
        "visits": 0,
    }

    response.set_cookie(key="session_id", value=session_id, httponly=True)
    return {
        "message": "Logged in (stored in local RAM)",
        "handled_by": _who_am_i(request),
        "sessions_in_this_ram": len(LOCAL_SESSIONS),
    }


@app.get("/me")
def me(request: Request, session_id: str | None = Cookie(default=None)):
    if not session_id or session_id not in LOCAL_SESSIONS:
        raise HTTPException(
            status_code=401,
            detail=f"Not logged in on {_who_am_i(request)['server']} (PID={os.getpid()})",
        )

    # Mutate stateful counter in local RAM
    LOCAL_SESSIONS[session_id]["visits"] += 1
    return {
        "handled_by": _who_am_i(request),
        "session_data": LOCAL_SESSIONS[session_id],
    }


@app.post("/logout")
def logout(
    response: Response,
    request: Request,
    session_id: str | None = Cookie(default=None),
):
    if session_id:
        LOCAL_SESSIONS.pop(session_id, None)
    response.delete_cookie("session_id")
    return {"message": "Logged out", "handled_by": _who_am_i(request)}