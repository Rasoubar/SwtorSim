-- Presets that Axiom members changed for everyone. Run once, before deploying the matching code:
-- wrangler d1 execute swtorsim-sync --remote --file=cloudflare/migrations/0004_shared_presets.sql
CREATE TABLE IF NOT EXISTS shared_presets (
  id INTEGER PRIMARY KEY AUTOINCREMENT, -- The version: newer is higher, and a number is never used twice
  name TEXT NOT NULL COLLATE NOCASE, -- e.g. 'Hatred' (file name of the run config)
  files_json TEXT,                -- JSON map of path to content. NULL: back to the built-in preset, or deleted
  shipped_hash TEXT NOT NULL DEFAULT '', -- The built-in version at that time (see shipped_presets.generated.js)
  saved_by TEXT NOT NULL,         -- Discord numeric ID (internal only)
  saved_by_name TEXT NOT NULL,    -- Discord display name (shown to Axiom members only)
  saved_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_shared_presets_name ON shared_presets (name, id DESC);
