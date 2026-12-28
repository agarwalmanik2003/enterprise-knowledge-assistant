-- Run as nexus_grafana. Checks do not print individual ticket details.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT current_user, current_database(), current_setting('default_transaction_read_only') AS read_only;
TABLE nexus_analytics.overview;
SELECT * FROM nexus_analytics.department_tickets ORDER BY tickets DESC, department;
SELECT day AT TIME ZONE 'Asia/Kolkata' AS local_day, resolved, tickets
FROM nexus_analytics.daily ORDER BY day;

-- Every check should return true, including when there are no submissions.
SELECT submitted = resolved + tickets + pending AS questions_balance,
       resolved = attempt_1 + attempt_2 + attempt_3 + general_ai AS stages_balance,
       tickets = (SELECT sum(tickets) FROM nexus_analytics.department_tickets) AS departments_balance,
       resolved = (SELECT coalesce(sum(resolved),0) FROM nexus_analytics.daily) AS daily_resolutions_balance,
       tickets = (SELECT coalesce(sum(tickets),0) FROM nexus_analytics.daily) AS daily_tickets_balance,
       least(tickets, 20) = (SELECT count(*) FROM nexus_analytics.recent_tickets) AS recent_tickets_balance
FROM nexus_analytics.overview;

-- Expect exactly the five approved columns and four SELECT grants.
SELECT column_name FROM information_schema.columns
WHERE table_schema = 'nexus_analytics' AND table_name = 'recent_tickets'
ORDER BY ordinal_position;
SELECT table_schema, table_name, privilege_type
FROM information_schema.role_table_grants
WHERE table_schema IN ('public', 'nexus_analytics') ORDER BY table_name;
SELECT count(*) AS unexpected_privileges
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname IN ('public','nexus_analytics') AND c.relkind IN ('r','v','m','p','f')
  AND (has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')
       OR has_any_column_privilege(current_user,c.oid,'INSERT,UPDATE,REFERENCES')
       OR (has_any_column_privilege(current_user,c.oid,'SELECT')
           AND NOT (n.nspname = 'nexus_analytics'
                    AND c.relname IN ('overview','department_tickets','daily','recent_tickets'))));
COMMIT;
