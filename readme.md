# Sticky Session Demo (FastAPI + PostgreSQL)

A small FastAPI project demonstrating **stateful, in-memory sessions** and why **sticky sessions** are required when running multiple server instances behind a load balancer like Nginx.

Each Python process stores logged-in sessions in its own RAM (`LOCAL_SESSIONS`). When a client logs in on one instance and a later request hits a different instance, that second instance doesn't have the session and returns `401 Unauthorized`.

---

## Project Structure

- [main.py](main.py) — FastAPI app with PostgreSQL connection pooling and `/login`, `/me`, and `/logout` endpoints.

---

## Prerequisites

- **Python** 3.10+ (project uses a `.venv` virtual environment)
- **PostgreSQL** running locally (or reachable via `DATABASE`)
- Python packages:
  - `fastapi`
  - `uvicorn`
  - `pydantic`
  - `psycopg`
  - `psycopg_pool`
  - `python-dotenv`
- **Nginx** *(optional)* — if you want to test load balancing and sticky sessions in front of multiple instances.

### Database Setup

The `/login` endpoint queries an `employee` table with these columns:

```sql
CREATE TABLE employee (
    emp_id SERIAL PRIMARY KEY,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL
);

INSERT INTO employee (first_name, last_name, email)
VALUES ('Alice', 'Smith', 'alice@example.com');
```

---

## Environment Variables

Copy `.env.example` to `.env` and fill in your PostgreSQL connection string (`main.py` loads it automatically via `python-dotenv`; `.env` is ignored by git):

```powershell
Copy-Item .env.example .env
```

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE` | *(required)* | PostgreSQL connection string used by `ConnectionPool` (e.g., `postgresql://<user>:<password>@127.0.0.1:5432/test_db`). |
| `SERVER_NAME` | `PORT <port>` | Label returned in `handled_by.server` to identify which instance served the request. |

---

## Running the App

Activate the virtual environment and start **two** separate instances on different ports to observe session isolation. (OS environment variables like `$env:SERVER_NAME` override values in `.env`.)

**Terminal 1 (Server 1 on port 8001):**

```powershell
.\.venv\Scripts\Activate.ps1
$env:SERVER_NAME = "SERVER-1"
uvicorn main:app --host 127.0.0.1 --port 8001
```

**Terminal 2 (Server 2 on port 8002):**

```powershell
.\.venv\Scripts\Activate.ps1
$env:SERVER_NAME = "SERVER-2"
uvicorn main:app --host 127.0.0.1 --port 8002
```

Interactive API docs are available at `http://127.0.0.1:8001/docs` (and `8002/docs`).

---

## API Endpoints

### `POST /login`
Authenticates an employee by email, creates a random session token (`secrets.token_urlsafe(24)`), stores the session in that process's `LOCAL_SESSIONS` dict, and sets an `HttpOnly` cookie named `session_id`.

**Request body:**
```json
{
  "email": "alice@example.com"
}
```

**Responses:**
- `200 OK`:
  ```json
  {
    "message": "Logged in (stored in local RAM)",
    "handled_by": { "server": "SERVER-1", "pid": 12345 },
    "sessions_in_this_ram": 1
  }
  ```
- `401 Unauthorized` — if the email does not exist in `employee`.

### `GET /me`
Reads the `session_id` cookie, looks it up in `LOCAL_SESSIONS`, increments `visits`, and returns the session data.

**Responses:**
- `200 OK`:
  ```json
  {
    "handled_by": { "server": "SERVER-1", "pid": 12345 },
    "session_data": {
      "emp_id": 1,
      "email": "alice@example.com",
      "name": "Alice Smith",
      "visits": 1
    }
  }
  ```
- `401 Unauthorized` — if the cookie is missing or not present in **this process's** `LOCAL_SESSIONS`.

### `POST /logout`
Removes the session from this process's `LOCAL_SESSIONS` and deletes the `session_id` cookie.

**Response (`200 OK`):**
```json
{
  "message": "Logged out",
  "handled_by": { "server": "SERVER-1", "pid": 12345 }
}
```

---

## Testing Sticky Session Behavior

Run these commands in PowerShell (`curl.exe` avoids the PowerShell `Invoke-WebRequest` alias for `curl`):

```powershell
# 1. Log in against SERVER-1 and save the session cookie
curl.exe -c cookies.txt -X POST http://127.0.0.1:8001/login `
  -H "Content-Type: application/json" `
  -d "{\"email\":\"alice@example.com\"}"

# 2. Call /me on SERVER-1 -> 200 OK (visits increments each time)
curl.exe -b cookies.txt http://127.0.0.1:8001/me

# 3. Call /me on SERVER-2 with the SAME cookie -> 401 Unauthorized
#    SERVER-2 does not have the session in its own RAM!
curl.exe -b cookies.txt http://127.0.0.1:8002/me

# 4. Log out from SERVER-1
curl.exe -b cookies.txt -c cookies.txt -X POST http://127.0.0.1:8001/logout
```

---

## Example Nginx Configuration

No Nginx config is included in this repository, but you can test behind Nginx with a config like this:

```nginx
upstream fastapi_backend {
    # Uncomment ip_hash to enable sticky sessions (same client -> same backend)
    # ip_hash;
    server 127.0.0.1:8001;
    server 127.0.0.1:8002;
}

server {
    listen 8080;

    location / {
        proxy_pass http://fastapi_backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

- **Without `ip_hash` (round-robin):** `/me` alternates between `SERVER-1` and `SERVER-2`, succeeding on the login server and returning `401` on the other.
- **With `ip_hash` (sticky session):** requests from the same client IP stay pinned to the same backend server, so `/me` succeeds consistently until that server restarts.

---

## Key Concepts in `main.py`

- **`@asynccontextmanager` + `lifespan`:** Opens the shared PostgreSQL `ConnectionPool` once on app startup and closes it cleanly inside `finally` on shutdown (even if an error interrupts the app).
- **Pydantic `BaseModel` (`LoginRequest`):** Automatically parses incoming JSON, validates the `email: str` field (returning `422` on invalid input), and documents the schema in `/docs`.
- **In-memory state (`LOCAL_SESSIONS`):** Useful for demonstrating sticky sessions, though it is lost on restart and not shared across processes. Production apps typically avoid relying solely on sticky sessions by using a shared store (e.g., Redis) or stateless tokens (e.g., JWT).
