CREATE INDEX IF NOT EXISTS chunks_english_fts_idx
ON chunks USING gin (to_tsvector('english', content));
