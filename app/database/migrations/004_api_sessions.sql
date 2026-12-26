CREATE TABLE IF NOT EXISTS api_sessions (
    session_id uuid PRIMARY KEY,
    token_hash text UNIQUE NOT NULL,
    profile text NOT NULL CHECK (profile IN
        ('employee','engineering','finance','hr','it_support','accounts')),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '24 hours'
);

-- Claim each operation before calling the workflow, even across processes.
CREATE TABLE IF NOT EXISTS api_requests (
    session_id uuid NOT NULL REFERENCES api_sessions(session_id),
    request_id uuid NOT NULL,
    fingerprint text NOT NULL,
    workflow_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (session_id, request_id)
);
