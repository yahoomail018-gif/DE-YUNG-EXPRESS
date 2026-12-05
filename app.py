import hashlib
import hmac
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from fastapi.staticfiles import StaticFiles
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "tracking.db"
DATABASE_URL = os.environ.get("DATABASE_URL")
STATIC_DIR = BASE_DIR / "static"
STAFF_PASSCODE = os.environ.get("STAFF_PASSCODE") or "055012"
STAFF_SESSION_COOKIE = "staff_session"
STAFF_SESSION_MAX_AGE = 8 * 60 * 60

app = FastAPI(title="De Yung Express Worldwide API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class DatabaseConnection:
    def __init__(self) -> None:
        self._is_postgres = bool(DATABASE_URL)
        self._cursor_factory: Any = None

        if self._is_postgres:
            try:
                import psycopg2
                from psycopg2.extras import RealDictCursor
            except ImportError as exc:
                raise RuntimeError(
                    "DATABASE_URL is set, but psycopg2-binary is not installed."
                ) from exc

            database_url = DATABASE_URL or ""
            if database_url.startswith("postgres://"):
                database_url = "postgresql://" + database_url[len("postgres://") :]
            self._connection: Any = psycopg2.connect(database_url)
            self._cursor_factory = RealDictCursor
        else:
            self._connection = sqlite3.connect(DB_PATH)
            self._connection.row_factory = sqlite3.Row

    def execute(self, query: str, parameters: tuple = ()) -> Any:
        if self._is_postgres:
            cursor = self._connection.cursor(cursor_factory=self._cursor_factory)
            cursor.execute(query.replace("?", "%s"), parameters)
            return cursor
        return self._connection.execute(query, parameters)

    def __enter__(self) -> "DatabaseConnection":
        return self

    def __exit__(self, exc_type: Any, *_: Any) -> None:
        try:
            if exc_type is None:
                self._connection.commit()
            else:
                self._connection.rollback()
        finally:
            self._connection.close()


def get_db() -> DatabaseConnection:
    return DatabaseConnection()


def init_db() -> None:
    event_id_type = (
        "BIGSERIAL PRIMARY KEY" if DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT"
    )
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS shipments (
                tracking_id TEXT PRIMARY KEY,
                sender TEXT NOT NULL,
                receiver TEXT NOT NULL,
                origin TEXT NOT NULL,
                destination TEXT NOT NULL,
                description TEXT NOT NULL,
                current_status TEXT NOT NULL,
                last_location TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS tracking_events (
                id {event_id_type},
                tracking_id TEXT NOT NULL,
                status TEXT NOT NULL,
                location TEXT NOT NULL,
                note TEXT,
                timestamp TEXT NOT NULL,
                FOREIGN KEY (tracking_id) REFERENCES shipments (tracking_id)
            )
            """
        )

init_db()


class ShipmentCreate(BaseModel):
    tracking_id: Optional[str] = None
    sender: str
    receiver: str
    origin: str
    destination: str
    description: str


class EventCreate(BaseModel):
    status: str
    location: str
    note: Optional[str] = ""


class StaffLogin(BaseModel):
    passcode: str


def create_staff_session() -> str:
    issued_at = str(int(time.time()))
    signature = hmac.new(
        STAFF_PASSCODE.encode("utf-8"),
        issued_at.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{issued_at}.{signature}"


def has_valid_staff_session(request: Request) -> bool:
    token = request.cookies.get(STAFF_SESSION_COOKIE, "")
    try:
        issued_at_text, signature = token.split(".", 1)
        if not issued_at_text.isascii() or not issued_at_text.isdecimal():
            return False
        issued_at = int(issued_at_text)
    except ValueError:
        return False

    now = int(time.time())
    if issued_at > now or now - issued_at > STAFF_SESSION_MAX_AGE:
        return False

    expected_signature = hmac.new(
        STAFF_PASSCODE.encode("utf-8"),
        issued_at_text.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(
        signature.encode("utf-8"),
        expected_signature.encode("ascii"),
    )


def require_staff(request: Request) -> None:
    if not has_valid_staff_session(request):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Staff authentication required",
        )


def format_shipment(conn: DatabaseConnection, row: Any) -> dict:
    events_rows = conn.execute(
        """
        SELECT status, location, note, timestamp
        FROM tracking_events
        WHERE tracking_id = ?
        ORDER BY id ASC
        """,
        (row["tracking_id"],),
    ).fetchall()

    return {
        "trackingId": row["tracking_id"],
        "sender": row["sender"],
        "receiver": row["receiver"],
        "origin": row["origin"],
        "destination": row["destination"],
        "description": row["description"],
        "currentStatus": row["current_status"],
        "lastLocation": row["last_location"],
        "events": [dict(e) for e in events_rows],
    }


def generate_unique_code(conn: DatabaseConnection) -> str:
    rows = conn.execute("SELECT tracking_id FROM shipments").fetchall()
    used = {r["tracking_id"].upper() for r in rows}
    num = 1002 + len(used)
    code = f"DYE-{num}"
    while code in used:
        num += 1
        code = f"DYE-{num}"
    return code


@app.get("/api/shipments")
def list_shipments(response: Response, _: None = Depends(require_staff)):
    response.headers["Cache-Control"] = "no-store"
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM shipments ORDER BY created_at DESC, tracking_id DESC"
        ).fetchall()
        return [format_shipment(conn, r) for r in rows]


@app.get("/api/shipments/{tracking_id}")
def get_shipment(tracking_id: str, response: Response):
    code = tracking_id.strip().upper()
    response.headers["Cache-Control"] = "no-store"
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM shipments WHERE UPPER(tracking_id) = ?",
            (code,),
        ).fetchone()
        if not row:
            raise HTTPException(
                status_code=404,
                detail="Shipment not found",
                headers={"Cache-Control": "no-store"},
            )
        return format_shipment(conn, row)


@app.delete("/api/shipments/{tracking_id}", status_code=204)
def delete_shipment(tracking_id: str, _: None = Depends(require_staff)):
    code = tracking_id.strip().upper()
    with get_db() as conn:
        row = conn.execute(
            "SELECT tracking_id FROM shipments WHERE UPPER(tracking_id) = ?",
            (code,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Shipment not found")

        conn.execute(
            "DELETE FROM tracking_events WHERE tracking_id = ?",
            (row["tracking_id"],),
        )
        conn.execute(
            "DELETE FROM shipments WHERE tracking_id = ?",
            (row["tracking_id"],),
        )
    return Response(status_code=204)


@app.post("/api/shipments", status_code=201)
def create_shipment(payload: ShipmentCreate, _: None = Depends(require_staff)):
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_db() as conn:
        code = (payload.tracking_id or "").strip().upper() or generate_unique_code(conn)
        existing = conn.execute(
            "SELECT 1 FROM shipments WHERE UPPER(tracking_id) = ?",
            (code,),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail=f"Tracking ID {code} already exists")

        conn.execute(
            """
            INSERT INTO shipments (
                tracking_id, sender, receiver, origin, destination,
                description, current_status, last_location, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code,
                payload.sender.strip(),
                payload.receiver.strip(),
                payload.origin.strip(),
                payload.destination.strip(),
                payload.description.strip(),
                "Order Created",
                payload.origin.strip(),
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO tracking_events (tracking_id, status, location, note, timestamp)
            VALUES (?, ?, ?, ?, ?)
            """,
            (code, "Order Created", payload.origin.strip(), "Shipment registered in system.", now),
        )
        row = conn.execute("SELECT * FROM shipments WHERE tracking_id = ?", (code,)).fetchone()
        return format_shipment(conn, row)


@app.post("/api/shipments/{tracking_id}/events", status_code=201)
def add_tracking_event(
    tracking_id: str,
    payload: EventCreate,
    _: None = Depends(require_staff),
):
    code = tracking_id.strip().upper()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM shipments WHERE UPPER(tracking_id) = ?",
            (code,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Shipment not found")

        actual_id = row["tracking_id"]
        loc = payload.location.strip()
        status = payload.status.strip()

        conn.execute(
            """
            INSERT INTO tracking_events (tracking_id, status, location, note, timestamp)
            VALUES (?, ?, ?, ?, ?)
            """,
            (actual_id, status, loc, (payload.note or "").strip(), now),
        )
        conn.execute(
            """
            UPDATE shipments
            SET current_status = ?, last_location = ?
            WHERE tracking_id = ?
            """,
            (status, loc, actual_id),
        )
        updated_row = conn.execute(
            "SELECT * FROM shipments WHERE tracking_id = ?",
            (actual_id,),
        ).fetchone()
        return format_shipment(conn, updated_row)


@app.post("/api/staff/login")
def staff_login(payload: StaffLogin, request: Request):
    if not hmac.compare_digest(
        payload.passcode.encode("utf-8"),
        STAFF_PASSCODE.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect passcode",
        )

    response = JSONResponse({"authenticated": True})
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        STAFF_SESSION_COOKIE,
        create_staff_session(),
        max_age=STAFF_SESSION_MAX_AGE,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="strict",
        path="/",
    )
    return response


@app.post("/api/staff/logout", status_code=204)
def staff_logout(request: Request):
    response = Response(status_code=204)
    response.delete_cookie(
        STAFF_SESSION_COOKIE,
        path="/",
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="strict",
    )
    return response


@app.get("/favicon.png", include_in_schema=False)
def favicon():
    return FileResponse(
        BASE_DIR / "image" / "favicon.png",
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/admin.html")
def open_admin(request: Request):
    if not has_valid_staff_session(request):
        return RedirectResponse("/staff-login.html", status_code=303)
    return FileResponse(
        STATIC_DIR / "admin.html",
        headers={"Cache-Control": "no-store"},
    )

app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")