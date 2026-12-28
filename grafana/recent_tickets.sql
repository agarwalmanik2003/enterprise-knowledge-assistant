-- Install once after setup.sql. Existing dashboards can run just this file.
BEGIN;
SET LOCAL ROLE knowledge_user;
SET LOCAL search_path = pg_catalog;

-- Enforce the column and row limits here, even for custom Grafana queries.
CREATE VIEW nexus_analytics.recent_tickets WITH (security_barrier = true) AS
SELECT ticket_id, assigned_department, created_at, rag_attempt_count, status
FROM public.support_tickets
ORDER BY created_at DESC, ticket_id DESC
LIMIT 20;

REVOKE ALL ON nexus_analytics.recent_tickets FROM PUBLIC;
GRANT SELECT ON nexus_analytics.recent_tickets TO nexus_grafana;
COMMIT;
