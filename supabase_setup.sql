-- Smart Kitchen Safety Monitor - Supabase setup
-- Run once in Supabase: SQL Editor -> New query -> paste -> Run

-- Sensor readings sent by the NodeMCU
create table if not exists public.readings (
  id          bigint generated always as identity primary key,
  created_at  timestamptz not null default now(),
  temperature real,
  humidity    real,
  light       integer,
  flame       boolean,
  window_open boolean,
  status      text
);

-- Commands written by the website and read by the NodeMCU (single row, id = 1)
create table if not exists public.commands (
  id          integer primary key,
  mode        text not null default 'auto' check (mode in ('auto', 'manual')),
  buzzer      boolean not null default false,
  lcd_message text not null default '',
  updated_at  timestamptz not null default now()
);
insert into public.commands (id) values (1) on conflict (id) do nothing;

-- Alerts sent by the NodeMCU when the status changes to WARNING or DANGER
create table if not exists public.alerts (
  id         bigint generated always as identity primary key,
  created_at timestamptz not null default now(),
  type       text not null,
  message    text not null
);

-- Row-level security
alter table public.readings enable row level security;
alter table public.commands enable row level security;
alter table public.alerts   enable row level security;

-- Device (NodeMCU, uses the anon / publishable key): may only add data and read commands
create policy "device inserts readings" on public.readings for insert to anon with check (true);
create policy "device inserts alerts"   on public.alerts   for insert to anon with check (true);
create policy "device reads commands"   on public.commands for select to anon using (true);

-- Website users (must be logged in): read data, read and change commands
create policy "users read readings"   on public.readings for select to authenticated using (true);
create policy "users read alerts"     on public.alerts   for select to authenticated using (true);
create policy "users read commands"   on public.commands for select to authenticated using (true);
create policy "users update commands" on public.commands for update to authenticated using (true) with check (true);
