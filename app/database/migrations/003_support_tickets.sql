CREATE TABLE IF NOT EXISTS support_tickets (
    ticket_id uuid PRIMARY KEY,
    session_id text NOT NULL,
    question_id uuid NOT NULL UNIQUE,
    user_id text NOT NULL,
    original_question text NOT NULL,
    assigned_department text CHECK (assigned_department IN
        ('engineering','finance','hr','it_support','accounts')),
    rag_attempt_count integer NOT NULL CHECK (rag_attempt_count BETWEEN 0 AND 3),
    escalation_reason text NOT NULL,
    attempt_summaries jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('simulated_open','simulated_triage')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
