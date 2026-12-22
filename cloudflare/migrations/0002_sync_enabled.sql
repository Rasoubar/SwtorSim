-- Remembers that a user deleted their cloud saves, so their other devices cannot upload them again.
-- Run once, before deploying the matching code:
-- wrangler d1 execute swtorsim-sync --remote --file=cloudflare/migrations/0002_sync_enabled.sql
ALTER TABLE user_files ADD COLUMN sync_enabled INTEGER NOT NULL DEFAULT 1;
