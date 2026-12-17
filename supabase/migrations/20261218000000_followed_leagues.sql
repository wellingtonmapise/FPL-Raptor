-- FPL Raptor: leagues users ask Raptor to follow, and when each user was last seen.
--
-- How to run: Supabase dashboard -> SQL Editor -> New query -> paste this file -> Run.
-- Safe before the code that uses it: the fetch skips requests until this
-- table exists, and nothing reads last_seen_at until it's there.
--
-- followed_leagues: a signed-in user asks to follow one of their own
-- mini-leagues (Account -> Your mini-leagues, behind SELF_SERVE_LEAGUES=true).
-- The app can only add 'pending' rows for itself, read its own rows and
-- remove them. The fetch (jobs/raptor/follow.py, secret key) checks limits,
-- league size and membership, then sets the status and pulls the league in.

create table public.followed_leagues (
  id           bigint generated always as identity primary key,
  user_id      uuid not null references auth.users (id) on delete cascade default auth.uid(),
  league_id    integer not null check (league_id > 0),
  league_name  text check (char_length(league_name) <= 80),
  status       text not null default 'pending'
                 check (status in ('pending', 'following', 'limit', 'not_found', 'too_big', 'not_member')),
  added_at     timestamptz not null default now(),
  checked_at   timestamptz,
  unique (user_id, league_id)
);

create index followed_leagues_status on public.followed_leagues (status);

alter table public.followed_leagues enable row level security;
create policy "own rows read" on public.followed_leagues
  for select to authenticated
  using ((select auth.uid()) = user_id);
create policy "own pending rows add" on public.followed_leagues
  for insert to authenticated
  with check ((select auth.uid()) = user_id and status = 'pending' and checked_at is null);
create policy "own rows remove" on public.followed_leagues
  for delete to authenticated
  using ((select auth.uid()) = user_id);

grant select, insert, delete on public.followed_leagues to authenticated;
grant all on public.followed_leagues to service_role;

-- When a signed-in user last opened the app (set at most once a day by
-- proxy.ts). The planner only plans for users seen in the last 14 days or
-- with notifications on, so the fetch stays inside its 30-minute limit.
alter table public.profiles add column if not exists last_seen_at timestamptz;
