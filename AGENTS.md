<!-- BEGIN:nextjs-agent-rules -->

# This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

# FPL Raptor project notes

- Two parts in one repo: the Next.js app at the root, and Python jobs in `jobs/` (uv, Python 3.12).
- The database schema lives in `supabase/migrations/`. Add new migrations as new files; don't edit applied ones.
- FPL money is tenths of a million (`65` = £6.5m). Every FPL API call goes through `jobs/raptor/fpl.py`.
- The web app reads Supabase with the publishable key only (row-level security applies). The secret key is for jobs in GitHub Actions and must never appear in app code.
- Signed-in pages use `lib/supabase/server.ts` (cookie session); public pages use `lib/supabase/public.ts` so they stay static. `proxy.ts` refreshes sessions.
- Pure data-shaping logic lives in `lib/` with Vitest tests (`lib/*.test.ts`).
- Checks: `npm run lint && npm test && npm run build` for the app; `cd jobs && uv run pytest` for the jobs.
- Light fetch: `python -m raptor.run --static` (`fetch-static.yml`, every 30 min via pg_cron, same `fetch-fpl` concurrency group) runs only `sync_static` plus the shadow price watch (`jobs/raptor/prices.py`); job name `fetch-static`.
- Dry runs: `DRY_RUN=1` makes `Database` log and skip every write and `PushSender` skip sends; workflows expose it as a `dry_run` input on manual runs.
- Push: `public/sw.js` shows notifications; `jobs/raptor/alerts.py` decides and sends them (every 15 min); the public VAPID key is in `lib/pushConfig.ts`, the private key only in secrets.
- Scheduling: Supabase pg_cron calls GitHub's workflow_dispatch for `alerts.yml` (every 15 min) and `fetch.yml` (every 3 h) via `private.dispatch_workflow`, with a fine-grained token in Vault (`github_dispatch_token`); GitHub's own cron is only a backup because it runs hours late. Keep both workflows dispatchable and in their concurrency groups. `keepalive.yml` (no schedule, so never paused) is dispatched weekly and re-enables both, since GitHub pauses scheduled workflows after 60 days without a commit; a new scheduled workflow goes in its list.
- Freshness: `lib/freshness.ts` decides when data is stale (last ok `fetch` over 7 hours old); the home page and `/api/status` (200 fresh, 503 stale, for an uptime monitor) both use it.
- League maths (awards, captains, ownership, rival) lives in `lib/league.ts`; the alerts job has a small Python twin for league pushes.
- Followed leagues: `FPL_LEAGUE_IDS` (always followed) plus users' requests in `followed_leagues`, checked each fetch by `jobs/raptor/follow.py` (limits 3 per user, 20 in all, 50 managers; membership). The app side is `lib/leagueFollow.ts` (keep its limits in step) and Account's `LeaguesSection`, behind `SELF_SERVE_LEAGUES=true`. Recaps and reactions are readable only by league members; standings stay readable to signed-in users because onboarding's team search spans every followed league.
- Planner scope: `optimizer/run.py` plans only active users (seen within 14 days via `profiles.last_seen_at`, set daily by `lib/supabase/proxy.ts`, or with push on), oldest plan first, within `PLAN_BUDGET_SECONDS`.
- Model: features in `jobs/raptor/model/features.py` are shared by training and live prediction; change them in one place and retrain (`uv run python -m raptor.model.train`) so `jobs/model/` matches.
- Shadow model: a model in `jobs/model/candidate/` makes `predict.py` also write `predictions_shadow` (never `predictions`, whose readers take the newest row regardless of version); `python -m raptor.model.shadow` compares it with the live model on final gameweeks. The season replay records `best_captain_points` (hindsight armband on the XI's top scorer) for the report's captain line.
- Optimizer: `jobs/raptor/optimizer/solve.py` is the integer program (PuLP 2.x with bundled CBC; pulp 3+/4 changed the API, so it's pinned `<3`). `inputs.py` derives free transfers, bank and selling prices from public FPL history. The web app reads the saved plan via `lib/plan.ts`.
- Chips: `jobs/raptor/optimizer/chips.py` tries each unused chip in each planned week and keeps it only above THRESHOLDS (or when it's about to expire). Planner settings (transfer penalty, hit margin, chip bars) were tuned on the 2024/25 replay; retune with `raptor.backtest.season --season 2024-25 --tag NAME ...` and check on 2025/26, not the other way round.
- Live scoring (provisional bonus, auto-subs, vice-captain) lives in `lib/live.ts`; Scout maths in `lib/scout.ts`.
- Recaps: `jobs/raptor/recaps.py` calls Gemini's OpenAI-compatible endpoint with the GEMINI_API_KEY secret (free tier); the model only sees the facts dict from `league_facts`. (GitHub Models was retired in July 2026.)
- Pitch view: `components/Pitch.tsx` draws slots; `lib/pitch.ts` builds them per page (team, live, plan). Shirts are plain club colours from `lib/kits.ts` (no crests or player photos). Any player name can open the card via `PlayerLink`; the card's data comes from `app/api/player/[id]` (our tables plus FPL's element-summary).
- Re-plan: `lib/replan.ts` turns a draft's first week into inputs (squad, sell, bank, free transfers left, chips); `requestReplan` in `app/planner/actions.ts` inserts `replan_requests`; a trigger dispatches `replan.yml`; `jobs/raptor/optimizer/replan.py` validates and calls `plan_from_inputs` (shared with the scheduled planner, so identical inputs give identical plans; a test checks this). UI: `components/ReplanSheet.tsx`, behind `REPLAN_ENABLED=true`.
- Build your own (planner): `lib/draft.ts` replays a list of moves (transfer, captain, swap, chip) over the next five gameweeks; `lib/draftData.ts` loads squad, prices, xP and fixtures; `components/DraftPlanner.tsx` is the UI; drafts save through `app/planner/actions.ts` into planner_drafts.
- Recap story: award cards are computed in `recap_cards` (recaps.py) and only captioned by the model; the League page renders them with `components/recap/` (RecapStory, Raptor avatars seeded by team id, Sticker art, all original drawings). Reactions go through `app/league/[id]/actions.ts`.
- Errors and limits: `instrumentation.ts` -> `lib/errorLog.ts` posts server errors to `log_app_error` (needs `ERROR_LOG_SECRET`, matched against Vault's `error_log_secret`; never throws). Ask Raptor's hourly limit is `use_ask_allowance()` in the database, with the in-memory count as a first guard.
- Ask Raptor: `app/api/ask/route.ts` streams NDJSON (status lines, then the answer). The loop is `lib/ask/agent.ts` (model call injected; tests use a scripted fake), tools over our data in `lib/ask/tools.ts` (`what_if` reuses `lib/draft.ts`), Gemini calls in `lib/ask/gemini.ts` (thought signatures on tool calls must be sent back untouched; `GEMINI_API_BASE` points it at a stand-in for local tests), context loading in `lib/ask/context.ts`. Every number in a reply should come from a tool or the squad brief.
