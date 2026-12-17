-- FPL Raptor: predictions from a candidate model, kept apart from the live ones.
--
-- How to run: Supabase dashboard -> SQL Editor -> New query -> paste this file -> Run.
-- Safe before the code: predictions skip the shadow table until it exists.
--
-- Every reader of public.predictions (planner, alerts, Team, Build your own,
-- the player card) takes the newest row per player and gameweek whatever its
-- model_version, so a candidate model writing there would quietly take over.
-- While jobs/model/candidate/ holds a model, the prediction job writes its
-- output here instead; nothing in the app reads this table. Compare the two
-- with: cd jobs && uv run --env-file .env python -m raptor.model.shadow

create table public.predictions_shadow (
  player_id        integer not null references public.players (id),
  gameweek_id      smallint not null references public.gameweeks (id),
  expected_points  numeric(5, 2) not null,
  model_version    text not null,
  created_at       timestamptz not null default now(),
  primary key (player_id, gameweek_id, model_version)
);

alter table public.predictions_shadow enable row level security;
grant all on public.predictions_shadow to service_role;
