-- Ask GIKI: identical passages in different editions (e.g. UG Prospectus 2021 and 2025) each keep their own provenance.
-- A global UNIQUE(content_hash) stored a shared passage only under the first document, so a newer edition could lose it
-- once the older one was superseded. Duplicates are collapsed when an answer is composed, not at storage time.
-- Idempotent: some development databases already carry UNIQUE(source_id, content_hash) from an earlier, withdrawn migration.
ALTER TABLE knowledge_chunks DROP CONSTRAINT IF EXISTS knowledge_chunks_content_hash_key;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conrelid = 'knowledge_chunks'::regclass AND contype = 'u'
                     AND pg_get_constraintdef(oid) = 'UNIQUE (source_id, content_hash)') THEN
        ALTER TABLE knowledge_chunks ADD CONSTRAINT knowledge_chunks_source_id_content_hash_key UNIQUE (source_id, content_hash);
    END IF;
END $$;
CREATE INDEX IF NOT EXISTS idx_knowledge_chunk_hash ON knowledge_chunks(content_hash);
