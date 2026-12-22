-- Lets deleted Galactic Axiom images be restored for 30 days. Run once, before deploying the matching code:
-- wrangler d1 execute swtorsim-sync --remote --file=cloudflare/migrations/0003_axiom_deleted_at.sql
ALTER TABLE axiom_entries ADD COLUMN deleted_at INTEGER;
