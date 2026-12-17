-- FPL Raptor: keep the scheduled workflows switched on.
--
-- How to run: Supabase dashboard -> SQL Editor -> New query -> paste this file -> Run.
-- Needs 20261005000000_schedule_via_supabase.sql first: it adds
-- private.dispatch_workflow, which uses the GitHub token in Vault.
--
-- GitHub pauses scheduled workflows in public repos after 60 days without a
-- commit, and a paused workflow may refuse the start requests this database
-- sends. Once a week this starts keepalive.yml, which has no schedule of its
-- own (so it is never paused) and switches fetch.yml and alerts.yml back on.
--
-- Scheduling by name replaces an existing job of the same name, so running
-- this file again is safe. To check it, see README, "Running the jobs on time".

select cron.schedule(
  'fpl-raptor-keepalive',
  '23 5 * * 1', -- Mondays 05:23 UTC
  $$select private.dispatch_workflow('keepalive.yml')$$
);
