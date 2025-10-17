# Agenda Dinâmica – Backend (Supabase + FastAPI) com Firebase JWT (opcional)

## Variáveis de ambiente
- `DATABASE_URL` = string do Postgres (ex.: a do Supabase)
- `REQUIRE_AUTH` = `true` para exigir JWT do Firebase (padrão: `false`)
- `FIREBASE_PROJECT_ID` = ID do projeto Firebase (exigido se `REQUIRE_AUTH=true`)
- `RUN_DB_MIGRATIONS` = `true` para aplicar `schema.sql` no startup (padrão: `true`)

## Rodar localmente
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL="postgresql://user:pass@host:6543/dbname"
uvicorn main:app --host 0.0.0.0 --port 8000
```

## Deploy (Render Free)
- Build: `pip install -r requirements.txt`
- Start: `uvicorn main:app --host 0.0.0.0 --port $PORT`
- Env Vars: `DATABASE_URL` (obrigatório), `REQUIRE_AUTH` (opcional), `FIREBASE_PROJECT_ID` (se exigir auth).
- Health check: `/health`

## Endpoints
- `GET /health`
- `GET/POST /municipalities`
- `GET/POST /exams`
- `GET/POST /availabilities`
- `GET/POST /patients`
- `GET /appointments` (filtros `municipalityId`, `date`)
- `POST /appointments` (bloqueio de sobreposição)
- `GET /appointments/available-slots?municipality_id=&exam_id=&start_date=YYYY-MM-DD`
- `GET /audit-log`
- `POST /seed`
