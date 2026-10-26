-- Dalila's error monitor (app/agents/monitor.py): one row per lint error of every
-- failing pass. Run once in the Supabase SQL editor of the marketplace project.
--
-- Dalila writes with the anon key and can only INSERT. Nobody using the anon or
-- authenticated role can read, change or delete these rows; read them as the
-- project owner (SQL editor, table view) or from a service with its own access.
-- The anon key is public, so anyone holding it could insert rows too. The CHECK
-- constraints limit what such rows can contain.

create table if not exists public.agent_errors (
    id            uuid primary key default gen_random_uuid(),
    created_at    timestamptz not null default now(),
    turn_id       uuid not null,                 -- groups the passes of one build
    thread_hash   text not null check (thread_hash ~ '^[0-9a-f]{16}$'),
    platform      text not null check (platform in ('agentic', 'automation')),
    node          text not null check (node in ('linter', 'assembler')),
    attempt       int  not null check (attempt between 0 and 10),  -- 0 = first pass, then each repair
    fixed_later   boolean,                       -- the turn's final lint was ok; null = unknown
    code          text not null check (length(code) <= 100),
    severity      text not null check (length(severity) <= 20),
    message       text not null check (length(message) <= 2000),
    fingerprint   text not null check (fingerprint ~ '^[0-9a-f]{16}$'),
    warning_codes text[] not null default '{}' check (cardinality(warning_codes) <= 50),
    node_types    text[] not null default '{}' check (cardinality(node_types) <= 100),
    likely_cause  text not null default '' check (length(likely_cause) <= 500),
    blame         text not null default 'unknown'
                  check (blame in ('planner', 'matcher', 'registry', 'assembler', 'linter_rule', 'unknown')),
    model         text not null default '' check (length(model) <= 100)
);

create index if not exists agent_errors_created_at on public.agent_errors (created_at desc);
create index if not exists agent_errors_fingerprint on public.agent_errors (fingerprint);
create index if not exists agent_errors_code on public.agent_errors (code);

alter table public.agent_errors enable row level security;

revoke all on public.agent_errors from anon, authenticated;
grant insert on public.agent_errors to anon;

drop policy if exists agent_errors_insert on public.agent_errors;
create policy agent_errors_insert on public.agent_errors
    for insert to anon with check (true);

-- Optional retention (anon cannot delete): keep 90 days. Needs the pg_cron extension.
-- select cron.schedule('agent_errors_retention', '17 3 * * *',
--     $$delete from public.agent_errors where created_at < now() - interval '90 days'$$);
