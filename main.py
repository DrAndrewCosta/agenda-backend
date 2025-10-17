
import os
import uuid
from typing import Optional, List, Any, Dict, Tuple
from datetime import datetime, timedelta, date, time

import asyncpg
from fastapi import FastAPI, HTTPException, Depends, Header, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Optional Firebase verification (no service account needed)
REQUIRE_AUTH = os.getenv("REQUIRE_AUTH", "false").lower() == "true"
FIREBASE_PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "")

# Use google-auth to verify Firebase ID tokens against public keys
VERIFY_FIREBASE = REQUIRE_AUTH and bool(FIREBASE_PROJECT_ID)
if VERIFY_FIREBASE:
    try:
        from google.oauth2 import id_token
        from google.auth.transport import requests as grequests
        _greq = grequests.Request()
    except Exception as e:
        raise RuntimeError("google-auth library required for Firebase verification. Add 'google-auth' to requirements.") from e

DATABASE_URL = os.getenv("DATABASE_URL", "")  # e.g., Supabase Postgres URI
RUN_DB_MIGRATIONS = os.getenv("RUN_DB_MIGRATIONS", "true").lower() == "true"

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is required (Supabase/Postgres).")

app = FastAPI(title="Agenda Dinâmica – Backend (Supabase + FastAPI)", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_headers=["*"],
    allow_methods=["*"],
    allow_credentials=True,
)

pool: Optional[asyncpg.Pool] = None

# --------------------
# Auth dependency
# --------------------
class User(BaseModel):
    uid: str
    email: Optional[str] = None

async def get_current_user(authorization: Optional[str] = Header(default=None)) -> Optional[User]:
    if not REQUIRE_AUTH:
        return None
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")
    token = authorization.split(" ", 1)[1].strip()
    if not VERIFY_FIREBASE:
        raise HTTPException(status_code=500, detail="Auth required but Firebase not configured")
    try:
        claims = id_token.verify_firebase_token(token, _greq, audience=FIREBASE_PROJECT_ID)
        return User(uid=claims.get("user_id", ""), email=claims.get("email"))
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid Firebase token: {e}")

# --------------------
# Models
# --------------------
class Municipality(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    responsible: str
    contact: str = ""
    status: str = "Active"
    tenantId: str = "default"

class Exam(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    duration: int
    bufferTime: int = 0

class Availability(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    municipalityId: str
    date: str      # YYYY-MM-DD
    startTime: str # HH:MM
    endTime: str   # HH:MM

class Patient(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    fullName: str
    phone: Optional[str] = ""
    notes: Optional[str] = ""

class Appointment(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    municipalityId: str
    patientId: str
    examId: str
    startDateTime: str  # ISO (naive ok)
    endDateTime: str    # ISO
    encaixe: bool = False

class AuditLog(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    action: str
    entity: str
    entityId: str
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat(sep=' ', timespec='seconds'))
    detail: Optional[str] = ""

# --------------------
# Utilities
# --------------------
def overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return not (a_end <= b_start or b_end <= a_start)

def dt_from_parts(d: str, t: str) -> datetime:
    return datetime.strptime(f"{d} {t}", "%Y-%m-%d %H:%M")

async def log(pool: asyncpg.Pool, action: str, entity: str, entity_id: str, detail: str = ""):
    async with pool.acquire() as conn:
        await conn.execute("""
            insert into audit_logs (id, action, entity, entity_id, timestamp, detail)
            values ($1,$2,$3,$4, now(), $5)
        """, str(uuid.uuid4()), action, entity, entity_id, detail)

# --------------------
# Startup / Shutdown
# --------------------
@app.on_event("startup")
async def on_startup():
    global pool
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
    if RUN_DB_MIGRATIONS:
        async with pool.acquire() as conn:
            await conn.execute((Path(__file__).parent / "schema.sql").read_text())

@app.on_event("shutdown")
async def on_shutdown():
    global pool
    if pool:
        await pool.close()

# --------------------
# Health
# --------------------
@app.get("/health")
async def health():
    return {"status": "ok"}

# --------------------
# Municipalities
# --------------------
@app.get("/municipalities", response_model=List[Municipality])
async def list_municipalities(user: Optional[User] = Depends(get_current_user)):
    async with pool.acquire() as conn:
        rows = await conn.fetch("select id, name, responsible, contact, status, tenant_id from municipalities order by name")
    return [Municipality(id=r["id"], name=r["name"], responsible=r["responsible"], contact=r["contact"], status=r["status"], tenantId=r["tenant_id"]) for r in rows]

@app.post("/municipalities", response_model=Municipality)
async def create_municipality(m: Municipality, user: Optional[User] = Depends(get_current_user)):
    async with pool.acquire() as conn:
        await conn.execute("""
            insert into municipalities (id, name, responsible, contact, status, tenant_id)
            values ($1,$2,$3,$4,$5,$6)
        """, m.id, m.name, m.responsible, m.contact, m.status, m.tenantId)
    await log(pool, "create", "municipality", m.id, f"Created municipality {m.name}")
    return m

# --------------------
# Exams
# --------------------
@app.get("/exams", response_model=List[Exam])
async def list_exams(user: Optional[User] = Depends(get_current_user)):
    async with pool.acquire() as conn:
        rows = await conn.fetch("select id, name, duration, buffer_time from exams order by name")
    return [Exam(id=r["id"], name=r["name"], duration=r["duration"], bufferTime=r["buffer_time"]) for r in rows]

@app.post("/exams", response_model=Exam)
async def create_exam(e: Exam, user: Optional[User] = Depends(get_current_user)):
    async with pool.acquire() as conn:
        await conn.execute("""
            insert into exams (id, name, duration, buffer_time)
            values ($1,$2,$3,$4)
        """, e.id, e.name, e.duration, e.bufferTime)
    await log(pool, "create", "exam", e.id, f"Created exam {e.name}")
    return e

# --------------------
# Availabilities
# --------------------
@app.get("/availabilities", response_model=List[Availability])
async def list_availabilities(municipalityId: Optional[str] = None, user: Optional[User] = Depends(get_current_user)):
    async with pool.acquire() as conn:
        if municipalityId:
            rows = await conn.fetch("""
                select id, municipality_id, date::text as date, to_char(start_time,'HH24:MI') as start_time, to_char(end_time,'HH24:MI') as end_time
                from availabilities where municipality_id = $1 order by date, start_time
            """, municipalityId)
        else:
            rows = await conn.fetch("""
                select id, municipality_id, date::text as date, to_char(start_time,'HH24:MI') as start_time, to_char(end_time,'HH24:MI') as end_time
                from availabilities order by date, start_time
            """)
    return [Availability(id=r["id"], municipalityId=r["municipality_id"], date=r["date"], startTime=r["start_time"], endTime=r["end_time"]) for r in rows]

@app.post("/availabilities", response_model=Availability)
async def create_availability(a: Availability, user: Optional[User] = Depends(get_current_user)):
    async with pool.acquire() as conn:
        await conn.execute("""
            insert into availabilities (id, municipality_id, date, start_time, end_time)
            values ($1,$2,$3,$4,$5)
        """, a.id, a.municipalityId, a.date, a.startTime, a.endTime)
    await log(pool, "create", "availability", a.id, f"Created availability for {a.date} {a.startTime}-{a.endTime}")
    return a

# --------------------
# Patients
# --------------------
@app.get("/patients", response_model=List[Patient])
async def list_patients(user: Optional[User] = Depends(get_current_user)):
    async with pool.acquire() as conn:
        rows = await conn.fetch("select id, full_name, phone, notes from patients order by full_name")
    return [Patient(id=r["id"], fullName=r["full_name"], phone=r["phone"], notes=r["notes"]) for r in rows]

@app.post("/patients", response_model=Patient)
async def create_patient(p: Patient, user: Optional[User] = Depends(get_current_user)):
    async with pool.acquire() as conn:
        await conn.execute("""
            insert into patients (id, full_name, phone, notes) values ($1,$2,$3,$4)
        """, p.id, p.fullName, p.phone, p.notes)
    await log(pool, "create", "patient", p.id, f"Created patient {p.fullName}")
    return p

# --------------------
# Appointments
# --------------------
@app.get("/appointments")
async def list_appointments(municipalityId: Optional[str] = None, date: Optional[str] = None, user: Optional[User] = Depends(get_current_user)):
    sql = "select id, municipality_id, patient_id, exam_id, start_ts, end_ts, encaixe from appointments"
    where = []
    args = []
    if municipalityId:
        where.append("municipality_id = $%d" % (len(args)+1))
        args.append(municipalityId)
    if date:
        where.append("cast(start_ts as date) = $%d" % (len(args)+1))
        args.append(date)
    if where:
        sql += " where " + " and ".join(where)
    sql += " order by start_ts"
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, *args)
    out = []
    for r in rows:
        out.append({
            "id": r["id"],
            "municipalityId": r["municipality_id"],
            "patientId": r["patient_id"],
            "examId": r["exam_id"],
            "startDateTime": r["start_ts"].isoformat(sep=' '),
            "endDateTime": r["end_ts"].isoformat(sep=' '),
            "encaixe": r["encaixe"],
        })
    return out

@app.post("/appointments", response_model=Appointment)
async def create_appointment(a: Appointment, user: Optional[User] = Depends(get_current_user)):
    # Validate fk
    async with pool.acquire() as conn:
        e = await conn.fetchval("select 1 from exams where id=$1", a.examId)
        if not e: raise HTTPException(status_code=404, detail="Exam not found")
        p = await conn.fetchval("select 1 from patients where id=$1", a.patientId)
        if not p: raise HTTPException(status_code=404, detail="Patient not found")
        m = await conn.fetchval("select 1 from municipalities where id=$1", a.municipalityId)
        if not m: raise HTTPException(status_code=404, detail="Municipality not found")
        # overlap check
        start_dt = datetime.fromisoformat(a.startDateTime.replace("Z",""))
        end_dt   = datetime.fromisoformat(a.endDateTime.replace("Z",""))
        rows = await conn.fetch("""
            select start_ts, end_ts from appointments where municipality_id=$1
        """, a.municipalityId)
        for r in rows:
            if overlaps(start_dt, end_dt, r["start_ts"], r["end_ts"]):
                raise HTTPException(status_code=409, detail="Time slot overlaps with an existing appointment")
        # insert
        await conn.execute("""
            insert into appointments (id, municipality_id, patient_id, exam_id, start_ts, end_ts, encaixe)
            values ($1,$2,$3,$4,$5,$6,$7)
        """, a.id, a.municipalityId, a.patientId, a.examId, start_dt, end_dt, a.encaixe)
    await log(pool, "create", "appointment", a.id, f"Appointment created for patient {a.patientId}")
    return a

# --------------------
# Available slots
# --------------------
class AvailableSlot(BaseModel):
    startTime: str
    endTime: str

@app.get("/appointments/available-slots", response_model=List[AvailableSlot])
async def available_slots(
    municipality_id: str = Query(..., alias="municipality_id"),
    exam_id: str = Query(..., alias="exam_id"),
    start_date: str = Query(..., alias="start_date"),
    user: Optional[User] = Depends(get_current_user)
):
    # load exam
    async with pool.acquire() as conn:
        ex = await conn.fetchrow("select duration, buffer_time from exams where id=$1", exam_id)
        if not ex:
            raise HTTPException(status_code=404, detail="Exam not found")
        duration = int(ex["duration"])
        buffer_minutes = int(ex["buffer_time"])

        av_rows = await conn.fetch("""
            select date::text as date, to_char(start_time,'HH24:MI') as start_time, to_char(end_time,'HH24:MI') as end_time
            from availabilities
            where municipality_id=$1 and date >= $2
            order by date, start_time
        """, municipality_id, start_date)

        ap_rows = await conn.fetch("""
            select start_ts, end_ts from appointments where municipality_id=$1
        """, municipality_id)

    busy: List[Tuple[datetime, datetime]] = [(r["start_ts"], r["end_ts"]) for r in ap_rows]

    slots: List[AvailableSlot] = []
    for r in av_rows:
        day_start = dt_from_parts(r["date"], r["start_time"])
        day_end   = dt_from_parts(r["date"], r["end_time"])
        cur = day_start
        while cur + timedelta(minutes=duration) <= day_end:
            candidate_start = cur
            candidate_end = candidate_start + timedelta(minutes=duration)

            conflict = False
            for b_start, b_end in busy:
                if overlaps(candidate_start, candidate_end, b_start, b_end):
                    cur = max(cur, b_end)
                    conflict = True
                    break
            if conflict:
                continue

            slots.append(AvailableSlot(startTime=candidate_start.isoformat(sep=' '),
                                       endTime=candidate_end.isoformat(sep=' ')))
            cur = candidate_end + timedelta(minutes=buffer_minutes)

    return slots

# --------------------
# Audit
# --------------------
@app.get("/audit-log", response_model=List[AuditLog])
async def get_audit(user: Optional[User] = Depends(get_current_user)):
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            select id, action, entity, entity_id, timestamp, detail
            from audit_logs order by timestamp desc limit 200
        """)
    return [AuditLog(id=r["id"], action=r["action"], entity=r["entity"], entityId=r["entity_id"], timestamp=r["timestamp"].isoformat(sep=' '), detail=r["detail"]) for r in rows]

# --------------------
# Seed
# --------------------
@app.post("/seed")
async def seed_demo(user: Optional[User] = Depends(get_current_user)):
    async with pool.acquire() as conn:
        # insert base data if empty
        has_mun = await conn.fetchval("select exists(select 1 from municipalities)")
        if not has_mun:
            mid = str(uuid.uuid4())
            await conn.execute("""
                insert into municipalities (id,name,responsible,contact,status,tenant_id)
                values ($1,'Município Exemplo','Resp A','(31) 99999-0000','Active','default')
            """, mid)

        has_exam = await conn.fetchval("select exists(select 1 from exams)")
        if not has_exam:
            exams = [
                ("Abdômen total", 20, 0),
                ("Rins e vias urinárias", 15, 0),
                ("Pelve", 15, 0),
                ("Mamas e axilas", 30, 0),
                ("Obstétrico", 20, 0),
            ]
            for (name, dur, buf) in exams:
                await conn.execute(
                    "insert into exams (id,name,duration,buffer_time) values ($1,$2,$3,$4)",
                    str(uuid.uuid4()), name, dur, buf
                )

        has_pat = await conn.fetchval("select exists(select 1 from patients)")
        if not has_pat:
            await conn.execute("""
                insert into patients (id, full_name, phone, notes)
                values ($1, 'Paciente Teste', '(31) 90000-0000', '')
            """, str(uuid.uuid4()))

        has_av = await conn.fetchval("select exists(select 1 from availabilities)")
        if not has_av:
            # today ranges
            d = datetime.now().date().isoformat()
            # get any municipality
            mun = await conn.fetchrow("select id from municipalities limit 1")
            if mun:
                await conn.execute("""
                    insert into availabilities (id, municipality_id, date, start_time, end_time) values
                    ($1,$2,$3,'08:00','12:00'), ($4,$2,$3,'13:00','17:00')
                """, str(uuid.uuid4()), mun["id"], d, str(uuid.uuid4()))

    return {"seeded": True}
