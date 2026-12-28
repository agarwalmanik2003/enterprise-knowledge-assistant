-- One-time install as a local administrator connected to knowledge_db.
-- Then run grafana/recent_tickets.sql for the restricted ticket panel.
-- A pre-existing role/schema aborts the transaction instead of inheriting permissions.
BEGIN;
CREATE ROLE nexus_grafana LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 5;
GRANT CONNECT ON DATABASE knowledge_db TO nexus_grafana;
ALTER ROLE nexus_grafana SET default_transaction_read_only = on;
ALTER ROLE nexus_grafana SET statement_timeout = '15s';
ALTER ROLE nexus_grafana SET search_path = pg_catalog, nexus_analytics;

CREATE SCHEMA nexus_analytics AUTHORIZATION knowledge_user;
SET LOCAL ROLE knowledge_user;
SET LOCAL search_path = pg_catalog;
REVOKE ALL ON SCHEMA nexus_analytics FROM PUBLIC;

-- Private projection. The workflow UUID is the question ID for both API and CLI.
-- The installed PostgresSaver stores scalar channels inline in root checkpoints.
-- Never count request rows, attempts, or historical snapshots as questions.
CREATE VIEW nexus_analytics._outcomes WITH (security_barrier = true) AS
WITH latest AS (
    SELECT DISTINCT ON (thread_id)
           thread_id, checkpoint->'channel_values' AS state,
           (checkpoint->>'ts')::timestamptz AS event_time
    FROM public.checkpoints
    WHERE checkpoint_ns = ''
      AND checkpoint->'channel_values'->>'question_id' = thread_id
    ORDER BY thread_id, checkpoint_id DESC
), questions AS (
    SELECT thread_id AS id FROM latest
    UNION
    SELECT workflow_id::text FROM public.api_requests WHERE workflow_id IS NOT NULL
    UNION
    SELECT question_id::text FROM public.support_tickets
)
SELECT CASE
         -- The ticket transaction can commit before LangGraph saves its last state.
         WHEN t.question_id IS NOT NULL THEN 'ticket'
         WHEN l.state->>'workflow_status' = 'resolved' AND l.state->>'action' = 'yes'
           THEN 'resolved'
         ELSE 'pending'
       END AS outcome,
       CASE WHEN l.state->>'answer_type' = 'general_ai' THEN 'general_ai'
            WHEN l.state->>'answer_type' = 'knowledge_base'
              THEN l.state->>'rag_attempt_count'
       END AS answer_stage,
       CASE WHEN t.question_id IS NOT NULL THEN t.created_at
            WHEN l.state->>'workflow_status' = 'resolved' THEN l.event_time
       END AS outcome_time,
       coalesce(t.assigned_department, 'triage') AS department
FROM questions q
LEFT JOIN latest l ON l.thread_id = q.id
LEFT JOIN public.support_tickets t ON t.question_id::text = q.id;

CREATE VIEW nexus_analytics.overview WITH (security_barrier = true) AS
SELECT count(*) AS submitted,
       count(*) FILTER (WHERE outcome = 'resolved') AS resolved,
       count(*) FILTER (WHERE outcome = 'ticket') AS tickets,
       count(*) FILTER (WHERE outcome = 'pending') AS pending,
       round(100.0 * count(*) FILTER (WHERE outcome = 'resolved') /
             nullif(count(*), 0), 2) AS resolution_rate,
       count(*) FILTER (WHERE outcome = 'resolved' AND answer_stage = '1') AS attempt_1,
       count(*) FILTER (WHERE outcome = 'resolved' AND answer_stage = '2') AS attempt_2,
       count(*) FILTER (WHERE outcome = 'resolved' AND answer_stage = '3') AS attempt_3,
       count(*) FILTER (WHERE outcome = 'resolved' AND answer_stage = 'general_ai') AS general_ai
FROM nexus_analytics._outcomes;

CREATE VIEW nexus_analytics.department_tickets WITH (security_barrier = true) AS
SELECT d.department, count(o.outcome) AS tickets
FROM (VALUES ('engineering'), ('finance'), ('hr'), ('it_support'), ('accounts'), ('triage')) d(department)
LEFT JOIN nexus_analytics._outcomes o ON o.department = d.department AND o.outcome = 'ticket'
GROUP BY d.department;

CREATE VIEW nexus_analytics.daily WITH (security_barrier = true) AS
SELECT date_trunc('day', outcome_time, 'Asia/Kolkata') AS day,
       count(*) FILTER (WHERE outcome = 'resolved') AS resolved,
       count(*) FILTER (WHERE outcome = 'ticket') AS tickets
FROM nexus_analytics._outcomes
WHERE outcome IN ('resolved', 'ticket')
GROUP BY 1;

REVOKE ALL ON ALL TABLES IN SCHEMA nexus_analytics FROM PUBLIC;
GRANT USAGE ON SCHEMA nexus_analytics TO nexus_grafana;
GRANT SELECT ON nexus_analytics.overview, nexus_analytics.department_tickets,
                nexus_analytics.daily TO nexus_grafana;
RESET ROLE;

-- Fail closed if a site-specific default grant exposes application data.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE (n.nspname = 'public' OR (n.nspname = 'nexus_analytics' AND c.relname = '_outcomes'))
          AND c.relkind IN ('r','v','m','p','f')
          AND has_any_column_privilege('nexus_grafana', c.oid, 'SELECT,INSERT,UPDATE,REFERENCES')
    ) OR has_schema_privilege('nexus_grafana', 'public', 'CREATE') THEN
        RAISE EXCEPTION 'Unexpected public privileges. Review grants before installing.';
    END IF;
END $$;
COMMIT;
