-- Dalila's monitor (app/agents/monitor.py): one row per turn where every agent ran
-- through to a built, lint-clean flow. Start and finish timestamps only. Run once
-- in the Supabase SQL editor of the marketplace project, like agent_errors.sql.
--
-- Same access as agent_errors: the anon key can only INSERT; read the rows as
-- the project owner or from a service with its own access.

create table if not exists public.agent_successes (
    id          uuid primary key default gen_random_uuid(),
    started_at  timestamptz not null,
    finished_at timestamptz not null,
    check (finished_at >= started_at and finished_at - started_at < interval '1 hour')
);

create index if not exists agent_successes_finished_at on public.agent_successes (finished_at desc);

alter table public.agent_successes enable row level security;

revoke all on public.agent_successes from anon, authenticated;
grant insert on public.agent_successes to anon;

drop policy if exists agent_successes_insert on public.agent_successes;
create policy agent_successes_insert on public.agent_successes
    for insert to anon with check (true);
