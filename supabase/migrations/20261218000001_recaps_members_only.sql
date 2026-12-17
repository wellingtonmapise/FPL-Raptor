-- FPL Raptor: only a league's members can read its recaps and reactions.
--
-- How to run: Supabase dashboard -> SQL Editor -> New query -> paste this file -> Run.
-- Run it before turning on SELF_SERVE_LEAGUES. Test it first on a testing
-- project with two accounts in different leagues: each should see only their
-- own league's recap.
--
-- Recaps are Raptor's own writing about a group of friends (first names and
-- roasts), so once anyone can add a league they're kept to that league.
-- Standings and squads stay readable to any signed-in user: they're public on
-- FPL anyway, and onboarding's team search looks across every followed league.
-- The jobs use the secret key, which bypasses these rules.

drop policy if exists "signed-in read" on public.recaps;
create policy "league members read" on public.recaps
  for select to authenticated
  using (
    exists (
      select 1
      from public.league_members lm
      join public.profiles p on p.fpl_team_id = lm.team_id
      where p.user_id = (select auth.uid()) and lm.league_id = recaps.league_id
    )
  );

drop policy if exists "signed-in read" on public.recap_reactions;
create policy "league members read" on public.recap_reactions
  for select to authenticated
  using (
    exists (
      select 1
      from public.league_members lm
      join public.profiles p on p.fpl_team_id = lm.team_id
      where p.user_id = (select auth.uid()) and lm.league_id = recap_reactions.league_id
    )
  );
