-- Adds the submitter's unique Discord username (moderators only). Run once, before deploying the matching code:
-- wrangler d1 execute swtorsim-sync --remote --file=cloudflare/migrations/0001_submitter_username.sql
ALTER TABLE dps_leaderboard ADD COLUMN submitter_username TEXT NOT NULL DEFAULT '';
