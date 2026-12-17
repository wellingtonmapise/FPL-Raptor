-- FPL Raptor: the price watch (shadow data for predicting price changes).
--
-- How to run: Supabase dashboard -> SQL Editor -> New query -> paste this file -> Run.
-- Safe before or after the code: the light fetch skips the watch until these
-- tables exist.
--
-- price_watch: one row per player, updated by every light fetch: net
-- transfers since his last price change (or the deadline) as a share of his
-- owners. price_change_scores: that share just before each real price change.
-- Only the jobs (secret key) read or write them; nothing in the app shows
-- them until the evidence says a prediction would be right most of the time.
-- See jobs/raptor/prices.py.

create table public.price_watch (
  player_id     integer primary key references public.players (id) on delete cascade,
  gameweek_id   smallint not null,
  now_cost      smallint not null,
  baseline_net  integer not null,
  net           integer not null,
  owners        integer not null,
  score         double precision not null,
  updated_at    timestamptz not null default now()
);

create table public.price_change_scores (
  id            bigint generated always as identity primary key,
  player_id     integer not null references public.players (id) on delete cascade,
  changed_at    timestamptz not null,
  direction     text not null check (direction in ('rise', 'fall')),
  score_before  double precision not null
);

create index price_change_scores_changed on public.price_change_scores (changed_at desc);

alter table public.price_watch enable row level security;
alter table public.price_change_scores enable row level security;
grant all on public.price_watch, public.price_change_scores to service_role;
