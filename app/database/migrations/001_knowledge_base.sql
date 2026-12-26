CREATE TABLE IF NOT EXISTS documents (
    document_id text PRIMARY KEY,
    title text NOT NULL,
    department text NOT NULL,
    category text,
    source_url text NOT NULL,
    access_groups text[] NOT NULL,
    sha256 text NOT NULL,
    metadata jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id text PRIMARY KEY,
    document_id text NOT NULL REFERENCES documents(document_id),
    chunk_index integer NOT NULL CHECK (chunk_index >= 0),
    content text NOT NULL,
    heading_path text[],
    token_count integer NOT NULL CHECK (token_count BETWEEN 1 AND 512),
    line_start integer NOT NULL CHECK (line_start >= 1),
    line_end integer NOT NULL CHECK (line_end >= line_start),
    embedding vector(384) NOT NULL,
    embedding_model text NOT NULL,
    embedding_input_hash text NOT NULL,
    metadata jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS documents_department_idx ON documents (department);
CREATE INDEX IF NOT EXISTS documents_access_groups_idx ON documents USING gin (access_groups);
-- The unique (document_id, chunk_index) B-tree also indexes document_id.
