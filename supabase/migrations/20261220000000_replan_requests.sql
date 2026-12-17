-- FPL Raptor: re-plan on demand from a Build your own draft.
--
-- How to run: Supabase dashboard -> SQL Editor -> New query -> paste this file -> Run.
-- Needs 20261005000000_schedule_via_supabase.sql first (the GitHub token in
-- Vault) and replan.yml on the main branch.
--
-- The app inserts a request (the draft's squad, selling prices, bank, free
-- transfers and chips left) for the signed-in user; a trigger starts
-- replan.yml with its id; the job (jobs/raptor/optimizer/replan.py, secret
-- key) checks it, solves, and writes the result back. Users can read their
-- own requests and add new ones: at most 10 a day, and one at a time.

create table public.replan_requests (
  id             bigint generated always as identity primary key,
  user_id        uuid not null references auth.users (id) on delete cascade default auth.uid(),
  from_gameweek  smallint not null,
  inputs         jsonb not null,
  status         text not null default 'pending' check (status in ('pending', 'running', 'done', 'failed')),
  result         jsonb,
  error          text,
  created_at     timestamptz not null default now(),
  finished_at    timestamptz
);

create index replan_requests_user on public.replan_requests (user_id, created_at desc);

alter table public.replan_requests enable row level security;
create policy "own rows read" on public.replan_requests
  for select to authenticated
  using ((select auth.uid()) = user_id);
create policy "own requests, a few a day" on public.replan_requests
  for insert to authenticated
  with check (
    (select auth.uid()) = user_id
    and status = 'pending' and result is null and error is null and finished_at is null
    and pg_column_size(inputs) < 8000
    and (
      select count(*) from public.replan_requests r
      where r.user_id = (select auth.uid()) and r.created_at > now() - interval '1 day'
    ) < 10
    and not exists (
      select 1 from public.replan_requests r
      where r.user_id = (select auth.uid())
        and r.status in ('pending', 'running')
        and r.created_at > now() - interval '10 minutes'
    )
  );

grant select, insert on public.replan_requests to authenticated;
grant all on public.replan_requests to service_role;

-- Like private.dispatch_workflow, with inputs for the workflow.
create or replace function private.dispatch_workflow_inputs(workflow text, inputs jsonb)
returns bigint
language plpgsql
security definer
set search_path = ''
as $$
declare
  token text;
begin
  if workflow !~ '^[a-z0-9_-]+\.yml$' then
    raise exception 'not a workflow file name: %', workflow;
  end if;

  select decrypted_secret into token
  from vault.decrypted_secrets
  where name = 'github_dispatch_token'
  limit 1;

  if token is null or token = '' then
    raise warning 'github_dispatch_token is not in Vault yet; % not started', workflow;
    return null;
  end if;

  return net.http_post(
    url := 'https://api.github.com/repos/wellingtonmapise/FPL-Raptor/actions/workflows/' || workflow || '/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || token,
      'Accept', 'application/vnd.github+json',
      'X-GitHub-Api-Version', '2022-11-28',
      'User-Agent', 'fpl-raptor-scheduler',
      'Content-Type', 'application/json'
    ),
    body := jsonb_build_object('ref', 'main', 'inputs', inputs),
    timeout_milliseconds := 10000
  );
end;
$$;

revoke all on function private.dispatch_workflow_inputs(text, jsonb) from public, anon, authenticated;

-- Each new request starts its own run of replan.yml.
create or replace function private.start_replan()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  perform private.dispatch_workflow_inputs('replan.yml', jsonb_build_object('request_id', new.id::text));
  return new;
end;
$$;

revoke all on function private.start_replan() from public, anon, authenticated;

create trigger replan_requests_start
  after insert on public.replan_requests
  for each row execute function private.start_replan();
