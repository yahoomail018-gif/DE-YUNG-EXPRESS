import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi.staticfiles import StaticFiles
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials, SecurityScopes
from pydantic import BaseModel
import secrets

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "tracking.db"
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="De Yung Express Worldwide API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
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
            """
            CREATE TABLE IF NOT EXISTS tracking_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tracking_id TEXT NOT NULL,
                status TEXT NOT NULL,
                location TEXT NOT NULL,
                note TEXT,
                timestamp TEXT NOT NULL,
                FOREIGN KEY (tracking_id) REFERENCES shipments (tracking_id)
            )
            """
        )

        count = conn.execute("SELECT COUNT(*) AS cnt FROM shipments").fetchone()["cnt"]
        if count == 0:
            now = datetime.now().strftime("%Y-%m-%d %H:%M")
            conn.execute(
                """
                INSERT INTO shipments (
                    tracking_id, sender, receiver, origin, destination,
                    description, current_status, last_location, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "DYE-1001",
                    "De Yung",
                    "Chidi Eze",
                    "Nsukka, Enugu",
                    "Victoria Island, Lagos",
                    "1x Parcel Box (Documents & Samples)",
                    "In Transit",
                    "Enugu Hub",
                    now,
                ),
            )
            sample_events = [
                ("Order Created", "Nsukka Dispatch Office", "Waybill generated and label attached.", now),
                ("Picked Up", "Nsukka Dispatch Office", "Collected by De Yung Express rider.", now),
                ("In Transit", "Enugu Hub", "Dispatched on linehaul toward Lagos.", now),
            ]
            for status, loc, note, ts in sample_events:
                conn.execute(
                    """
                    INSERT INTO tracking_events (tracking_id, status, location, note, timestamp)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    ("DYE-1001", status, loc, note, ts),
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


def format_shipment(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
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


def generate_unique_code(conn: sqlite3.Connection) -> str:
    rows = conn.execute("SELECT tracking_id FROM shipments").fetchall()
    used = {r["tracking_id"].upper() for r in rows}
    num = 1002 + len(used)
    code = f"DYE-{num}"
    while code in used:
        num += 1
        code = f"DYE-{num}"
    return code


@app.get("/api/shipments")
def list_shipments():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM shipments ORDER BY rowid DESC").fetchall()
        return [format_shipment(conn, r) for r in rows]


@app.get("/api/shipments/{tracking_id}")
def get_shipment(tracking_id: str):
    code = tracking_id.strip().upper()
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM shipments WHERE UPPER(tracking_id) = ?",
            (code,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Shipment not found")
        return format_shipment(conn, row)


@app.post("/api/shipments", status_code=201)
def create_shipment(payload: ShipmentCreate):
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
def add_tracking_event(tracking_id: str, payload: EventCreate):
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


security = HTTPBasic()

@app.get("/admin.html")
def open_admin(credentials: HTTPBasicCredentials = Depends(security)):
    valid_user = secrets.compare_digest(credentials.username, "kcee")
    valid_pass = secrets.compare_digest(credentials.password, "055012")
    if not (valid_user and valid_pass):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Basic"},
        )
    return FileResponse("static/admin.html")

app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")