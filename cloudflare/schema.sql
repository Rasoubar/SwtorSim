-- SwtorSim Cloudflare D1 Schema (100% D1-only, no R2 / no credit card required)
-- Run via: wrangler d1 execute swtorsim-sync --remote --file=cloudflare/schema.sql
-- Or locally: wrangler d1 execute swtorsim-sync --local --file=cloudflare/schema.sql
-- A database created before 2026-12-22 also needs cloudflare/migrations/, BEFORE the new code is deployed.

-- 1. Cross-device custom user files (rotations, run configs, builds, choices)
CREATE TABLE IF NOT EXISTS user_files (
  user_id TEXT PRIMARY KEY,       -- Discord numeric snowflake ID
  files_json TEXT NOT NULL,       -- Serialized swtor_custom_files JSON map
  byte_size INTEGER NOT NULL,     -- UTF-8 byte length (enforced <= 1 MB)
  updated_at INTEGER NOT NULL,    -- Unix epoch ms (optimistic concurrency)
  sync_enabled INTEGER NOT NULL DEFAULT 1 -- 0 after the user deleted their cloud data: uploads are refused until they turn
                                          -- sync on. Otherwise when it was turned on (1: before that was recorded)
);

-- 2a. Galactic Axiom image binaries (compressed WebP/PNG/JPEG <= 850 KB, cached at Cloudflare edge)
CREATE TABLE IF NOT EXISTS axiom_images (
  image_key TEXT PRIMARY KEY,     -- e.g. '<uuid>.webp'
  data BLOB NOT NULL,             -- Validated image bytes
  content_type TEXT NOT NULL,     -- 'image/webp' | 'image/png' | 'image/jpeg'
  byte_size INTEGER NOT NULL,
  created_at INTEGER NOT NULL
);

-- 2b. Galactic Axiom showcase metadata
CREATE TABLE IF NOT EXISTS axiom_entries (
  id TEXT PRIMARY KEY,            -- UUID v4
  title TEXT NOT NULL,
  discipline TEXT NOT NULL,       -- Validated against the 24 SWTOR spec IDs
  combat_style TEXT NOT NULL,
  faction TEXT NOT NULL,          -- 'imp' | 'pub'
  image_key TEXT NOT NULL UNIQUE, -- References axiom_images.image_key
  content_type TEXT NOT NULL,     -- 'image/webp' | 'image/png' | 'image/jpeg'
  byte_size INTEGER NOT NULL,
  author TEXT NOT NULL,           -- Display name (editable by uploader)
  loadout_json TEXT,              -- Optional JSON object (tactical, implants, etc.)
  notes TEXT NOT NULL DEFAULT '',
  uploaded_by TEXT NOT NULL,      -- Uploader's Discord numeric ID (internal only)
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  deleted_at INTEGER              -- Set when deleted: hidden, restorable for 30 days, then removed
);

CREATE INDEX IF NOT EXISTS idx_axiom_discipline ON axiom_entries (discipline);
CREATE INDEX IF NOT EXISTS idx_axiom_updated ON axiom_entries (updated_at DESC);

-- 3. DPS Leaderboard entries (SwtorSim simulated benchmarks with attached run_config & rotation)
CREATE TABLE IF NOT EXISTS dps_leaderboard (
  id TEXT PRIMARY KEY,            -- UUID v4
  patch TEXT NOT NULL,            -- e.g. '7.6' | '8.0'
  discipline TEXT NOT NULL,       -- Validated against the 24 SWTOR spec IDs
  combat_style TEXT NOT NULL,
  faction TEXT NOT NULL,          -- 'imp' | 'pub'
  dummy_hp INTEGER NOT NULL,      -- e.g. 6500000 | 10000000
  dps REAL NOT NULL,              -- Mean simulated DPS
  duration_sec REAL NOT NULL,     -- Mean fight duration in seconds
  iterations INTEGER NOT NULL DEFAULT 1, -- Monte Carlo batch count
  player_name TEXT NOT NULL,      -- Discord display name of the submitter (never typed by hand)
  submitter_id TEXT NOT NULL,     -- Discord numeric snowflake ID (shown to moderators only)
  submitter_username TEXT NOT NULL DEFAULT '', -- Unique Discord username (shown to moderators only)
  run_config_json TEXT NOT NULL,  -- Attached run_config JSON (enables "Load & Verify in Sim")
  rotation_json TEXT NOT NULL,    -- Attached rotation JSON (enables "Load & Verify in Sim")
  stats_json TEXT NOT NULL,       -- Attached character stats JSON (validated against IR/Aug budget)
  notes TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'approved' | 'rejected'
  reviewed_by TEXT,               -- Moderator Discord ID (internal only)
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lb_rank
  ON dps_leaderboard (status, patch, discipline, dummy_hp, dps DESC);
CREATE INDEX IF NOT EXISTS idx_lb_submitter
  ON dps_leaderboard (submitter_id, discipline, patch);

-- 4. Presets that Axiom members changed for everyone. Every save is a new row; the newest row of a name counts.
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
