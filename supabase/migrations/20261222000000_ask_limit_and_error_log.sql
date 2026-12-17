-- FPL Raptor: a real hourly limit for Ask Raptor, and a log of server errors.
--
-- How to run: Supabase dashboard -> SQL Editor -> New query -> paste this file -> Run.
-- Safe before the code, and the code is safe before this: without these
-- functions the app keeps its old per-server limit and logs nothing.

-- ---------------------------------------------------------------------------
-- Ask Raptor: 40 questions per user per hour, counted in the database, so the
-- limit holds across Vercel's servers (the old one lived in each server's
-- memory and reset whenever a new one started). Users can't read or change
-- the counts: only this function touches them.
-- ---------------------------------------------------------------------------

create table public.ask_usage (
  id        bigint generated always as identity primary key,
  user_id   uuid not null references auth.users (id) on delete cascade,
  asked_at  timestamptz not null default now()
);

create index ask_usage_user on public.ask_usage (user_id, asked_at desc);
alter table public.ask_usage enable row level security;
grant all on public.ask_usage to service_role;

-- Records one question for the signed-in user and says whether it's allowed.
create or replace function public.use_ask_allowance()
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
declare
  uid uuid := auth.uid();
  used integer;
begin
  if uid is null then
    return false;
  end if;
  -- One question at a time per user, so two at once can't both squeeze in.
  perform pg_advisory_xact_lock(hashtextextended('ask:' || uid::text, 0));
  select count(*) into used
  from public.ask_usage
  where user_id = uid and asked_at > now() - interval '1 hour';
  if used >= 40 then
    return false;
  end if;
  insert into public.ask_usage (user_id) values (uid);
  delete from public.ask_usage where user_id = uid and asked_at < now() - interval '1 day';
  return true;
end;
$$;

revoke all on function public.use_ask_allowance() from public, anon;
grant execute on function public.use_ask_allowance() to authenticated;

-- ---------------------------------------------------------------------------
-- Server errors: instrumentation.ts reports every error the Next.js server
-- catches (pages, route handlers, server actions) through log_app_error.
-- The function only writes when given the secret stored in Vault as
-- 'error_log_secret' (the same value as ERROR_LOG_SECRET in Vercel), so
-- nobody else can fill the table. Kept for 30 days. Read it in the Table
-- Editor, or: select * from app_errors order by created_at desc limit 20;
-- ---------------------------------------------------------------------------

create table public.app_errors (
  id          bigint generated always as identity primary key,
  created_at  timestamptz not null default now(),
  message     text not null,
  digest      text,
  path        text,
  route       text,
  kind        text
);

create index app_errors_created on public.app_errors (created_at desc);
alter table public.app_errors enable row level security;
grant all on public.app_errors to service_role;

create or replace function public.log_app_error(secret text, message text, digest text, path text, route text, kind text)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  expected text;
begin
  select decrypted_secret into expected
  from vault.decrypted_secrets
  where name = 'error_log_secret'
  limit 1;
  if expected is null or expected = '' or secret is distinct from expected then
    return;
  end if;
  insert into public.app_errors (message, digest, path, route, kind)
  values (left(coalesce(message, ''), 1000), left(digest, 100), left(path, 300), left(route, 200), left(kind, 20));
  delete from public.app_errors where created_at < now() - interval '30 days';
end;
$$;

revoke all on function public.log_app_error(text, text, text, text, text, text) from public;
grant execute on function public.log_app_error(text, text, text, text, text, text) to anon, authenticated;
