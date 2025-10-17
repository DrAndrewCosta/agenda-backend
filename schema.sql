
-- Basic schema for Agenda (Supabase Postgres)

create table if not exists municipalities (
  id text primary key,
  name text not null,
  responsible text not null,
  contact text default '',
  status text default 'Active',
  tenant_id text default 'default'
);

create table if not exists exams (
  id text primary key,
  name text not null,
  duration integer not null,
  buffer_time integer default 0
);

create unique index if not exists uq_exams_name on exams(name);

create table if not exists patients (
  id text primary key,
  full_name text not null,
  phone text default '',
  notes text default ''
);

create table if not exists availabilities (
  id text primary key,
  municipality_id text not null references municipalities(id) on delete cascade,
  date date not null,
  start_time time not null,
  end_time time not null
);

create index if not exists idx_avail_mun_date on availabilities(municipality_id, date);

create table if not exists appointments (
  id text primary key,
  municipality_id text not null references municipalities(id) on delete cascade,
  patient_id text not null references patients(id) on delete cascade,
  exam_id text not null references exams(id) on delete cascade,
  start_ts timestamp not null,
  end_ts timestamp not null,
  encaixe boolean default false
);

create index if not exists idx_appt_mun_start on appointments(municipality_id, start_ts);

create table if not exists audit_logs (
  id text primary key,
  action text not null,
  entity text not null,
  entity_id text not null,
  timestamp timestamp not null default now(),
  detail text default ''
);
