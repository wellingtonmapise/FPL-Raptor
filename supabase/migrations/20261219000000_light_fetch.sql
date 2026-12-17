-- FPL Raptor: start the light fetch (news and prices) every 30 minutes.
--
-- How to run: Supabase dashboard -> SQL Editor -> New query -> paste this file -> Run.
-- Needs 20261005000000_schedule_via_supabase.sql first (private.dispatch_workflow
-- and the GitHub token in Vault), and fetch-static.yml on the main branch.
--
-- Minutes 2 and 32 keep clear of the full fetch (minute 17, every 3 hours),
-- which shares its concurrency group. Scheduling by name replaces an existing
-- job of the same name, so running this again is safe. To stop it:
--   select cron.unschedule('fpl-raptor-fetch-static');

select cron.schedule(
  'fpl-raptor-fetch-static',
  '2,32 * * * *',
  $$select private.dispatch_workflow('fetch-static.yml')$$
);
