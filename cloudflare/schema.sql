-- SwtorSim Cloudflare D1 Schema
-- Run via: wrangler d1 execute swtorsim-sync --remote --file=cloudflare/schema.sql
-- Or locally: wrangler d1 execute swtorsim-sync --local --file=cloudflare/schema.sql

-- 1. Cross-device custom user files (rotations, run configs, builds, choices)
CREATE TABLE IF NOT EXISTS user_files (
  user_id TEXT PRIMARY KEY,       -- Discord numeric snowflake ID
  files_json TEXT NOT NULL,       -- Serialized swtor_custom_files JSON map
  byte_size INTEGER NOT NULL,     -- UTF-8 byte length (enforced <= 1 MB)
  updated_at INTEGER NOT NULL     -- Unix epoch ms (optimistic concurrency)
);

-- 2. Galactic Axiom showcase entries (metadata in D1, image binary in R2)
CREATE TABLE IF NOT EXISTS axiom_entries (
  id TEXT PRIMARY KEY,            -- UUID v4
  title TEXT NOT NULL,
  discipline TEXT NOT NULL,       -- Validated against the 24 SWTOR spec IDs
  combat_style TEXT NOT NULL,
  faction TEXT NOT NULL,          -- 'imp' | 'pub'
  r2_key TEXT NOT NULL UNIQUE,    -- e.g. 'axiom/<uuid>.webp'
  content_type TEXT NOT NULL,     -- 'image/webp' | 'image/png' | 'image/jpeg'
  byte_size INTEGER NOT NULL,
  author TEXT NOT NULL,           -- Display name (editable by uploader)
  loadout_json TEXT,              -- Optional JSON object (tactical, implants, etc.)
  notes TEXT NOT NULL DEFAULT '',
  uploaded_by TEXT NOT NULL,      -- Uploader's Discord numeric ID
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_axiom_discipline ON axiom_entries (discipline);
CREATE INDEX IF NOT EXISTS idx_axiom_updated ON axiom_entries (updated_at DESC);

-- 3. DPS Leaderboard entries (simulated benchmarks and/or verified combat-log parses)
CREATE TABLE IF NOT EXISTS dps_leaderboard (
  id TEXT PRIMARY KEY,            -- UUID v4
  category TEXT NOT NULL,         -- 'sim' | 'parse'
  patch TEXT NOT NULL,            -- e.g. '7.6' | '8.0'
  discipline TEXT NOT NULL,       -- Validated against the 24 SWTOR spec IDs
  combat_style TEXT NOT NULL,
  faction TEXT NOT NULL,          -- 'imp' | 'pub'
  dummy_hp INTEGER NOT NULL,      -- e.g. 6500000 | 10000000
  dps REAL NOT NULL,              -- Mean DPS (sim) or fight DPS (parse)
  duration_sec REAL NOT NULL,     -- Mean/fight duration in seconds
  iterations INTEGER NOT NULL DEFAULT 1, -- Batch count (sim) or 1 (parse)
  player_name TEXT NOT NULL,      -- Display name (defaults to Discord username)
  submitter_id TEXT NOT NULL,     -- Discord numeric snowflake ID
  run_config_json TEXT,           -- Attached run_config JSON (enables "Load & Verify in Sim")
  rotation_json TEXT,             -- Attached rotation JSON (enables "Load & Verify in Sim")
  proof_r2_key TEXT,              -- Optional R2 key for combat log / screenshot proof
  notes TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending', -- 'pending' | 'approved' | 'rejected'
  reviewed_by TEXT,               -- Moderator Discord ID
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_lb_rank
  ON dps_leaderboard (status, category, patch, discipline, dummy_hp, dps DESC);
CREATE INDEX IF NOT EXISTS idx_lb_submitter
  ON dps_leaderboard (submitter_id, discipline, category, patch);
