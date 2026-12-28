# Nexus operations dashboard

[Open local Grafana](http://127.0.0.1:3000/d/nexus-operations/nexus-c2b7-ai-resolutions-and-support) · [Importable dashboard](nexus.json) · [Aggregate views](setup.sql) · [Ticket view](recent_tickets.sql) · [Read-only checks](verify.sql)

Grafana queries three aggregate views and one restricted ticket view in `knowledge_db`. It works with FastAPI and React stopped and never calls Groq. Refresh is every five minutes. The dashboard includes all retained Nexus workflows, including local tests and CLI runs saved in the same database.

## On the configured Mac

Grafana runs as a Homebrew service bound to `127.0.0.1:3000`. PostgreSQL must be available on port 5432. Start the services if stopped.

```sh
brew services start postgresql@18
brew services start grafana
curl -fsS http://127.0.0.1:3000/api/health
open http://127.0.0.1:3000/d/nexus-operations/nexus-c2b7-ai-resolutions-and-support
```

Sign in as `admin`. To paste the initial Grafana password privately, run `pbcopy < ~/.config/nexus-grafana/admin-password`, paste it in Grafana, then clear the clipboard with `pbcopy < /dev/null`. Use a private clipboard. If you changed the password in Grafana, use the updated one. The data source is already connected. Use `brew services stop grafana` to stop just the dashboard service.

## How the metrics work

The [workflow](../app/agent/service.py) uses one UUID as both question ID and LangGraph thread ID. [Feedback](../app/agent/feedback.py) records the action and [routing](../app/agent/routing.py) marks acceptance as resolved. The [ticket table](../app/database/migrations/003_support_tickets.sql) allows one ticket per question.

The private view keeps the latest root checkpoint for each Nexus thread and combines distinct IDs from checkpoints, linked API requests and tickets. A saved ticket wins over an older checkpoint if the workflow stopped between writes. Requests without a workflow ID cannot identify a separate question. A new submission with a new workflow counts again even if its text is identical.

| Panel | Definition |
|---|---|
| Total questions | All distinct saved question IDs. Attempts, feedback, refreshes and retries within one workflow count once. |
| Resolved by AI | Latest state has `workflow_status=resolved` and `action=yes`, with no ticket. Measures user acceptance, not factual accuracy. |
| Tickets raised | Questions with a stored simulated support ticket, including explicit support requests. |
| Pending | Submitted minus resolved minus ticketed. Includes waiting, abandoned and interrupted workflows. |
| AI resolution rate | 100 × resolved / submitted, including pending in the denominator. Empty datasets show a dash. |
| Where AI resolved the question | Accepted knowledge-base answers grouped by completed RAG attempt 1, 2 or 3. Accepted `general_ai` answers count separately even though the attempt counter stays at 3. |
| Tickets by department | Uses the ticket's assigned department. Unassigned tickets appear as Triage. |
| Question outcomes | The donut uses the same three counts as the cards. Resolved + Escalated (tickets raised) + Pending = Total questions. |
| Daily outcomes | Counts the resolved checkpoint timestamp and ticket creation timestamp on their respective calendar days in Asia/Kolkata. Missing days show zero. Today can be partial. |
| Recent Support Tickets | Latest 20 simulated tickets across all sessions, newest first. Shows ticket ID, assigned department, creation time in IST, completed RAG attempts and status. Open means assigned. Triage means awaiting assignment. |

Only the daily chart follows the time picker. Use whole-day ranges. The cards and breakdowns are all-time snapshots. The dashboard SQL is in each panel's `targets[0].rawSql` in [nexus.json](nexus.json). To inspect the underlying aggregates directly, run these as the reporting role.

```sql
SELECT * FROM nexus_analytics.overview;
SELECT * FROM nexus_analytics.department_tickets ORDER BY tickets DESC;
SELECT * FROM nexus_analytics.daily ORDER BY day;
```

**Storage assumption.** The installed LangGraph saver keeps scalar fields under `checkpoint.channel_values` in root checkpoints. The terminal checkpoint timestamp represents resolution time. Recheck these assumptions after a saver upgrade or retention change. Views recalculate from saved records without an ETL job or new application tables.

## Upgrade an existing eight-panel dashboard

As a database administrator, run the following command once from the project root. Skip it if the ticket view is installed.

```sh
psql -X -v ON_ERROR_STOP=1 -d knowledge_db -f grafana/recent_tickets.sql
```

Run the reader checks below, then reimport [nexus.json](nexus.json) with the same data source and dashboard UID. Confirm the dashboard update. Refreshing data alone does not load a changed JSON file.

## Fresh setup on another Mac

Skip this section on the configured Mac. Run from the project root after [setting up Nexus](../docs/DEPLOYMENT_GUIDE.md). The commands assume Homebrew, PostgreSQL 18, the `knowledge_user` table owner and a local database administrator with permission to create roles and switch to that owner.

### 1. Protect the dedicated login

Keep an administrator connection open until verification succeeds. Identify the active file, back it up and edit it as its owner.

```sh
export PATH="$(brew --prefix postgresql@18)/bin:$PATH"
HBA=$(psql -X -At -d knowledge_db -c 'SHOW hba_file')
cp -p "$HBA" "$HBA.before-nexus-grafana-$(date +%Y%m%d-%H%M%S)"
```

Insert this block **above existing rules**, preserving everything else. [PostgreSQL uses the first matching rule](https://www.postgresql.org/docs/18/auth-pg-hba-conf.html). These entries target only the new login.

```text
# BEGIN nexus_grafana: role-only authentication
local   all   nexus_grafana                    scram-sha-256
host    all   nexus_grafana   127.0.0.1/32     scram-sha-256
host    all   nexus_grafana   ::1/128          scram-sha-256
# END nexus_grafana
```

In an administrator `psql -X -d knowledge_db` session, check for zero parse errors and confirm the first three rules. If a check fails, correct the file before reloading.

```sql
SELECT line_number, error FROM pg_hba_file_rules WHERE error IS NOT NULL;
SELECT rule_number, user_name, auth_method FROM pg_hba_file_rules ORDER BY 1 LIMIT 3;
SELECT pg_reload_conf();
```

Install the views once and set a unique password through psql's interactive prompt. Save it in your password manager. No restart is needed.

```sh
psql -X -v ON_ERROR_STOP=1 -d knowledge_db -f grafana/setup.sql
psql -X -v ON_ERROR_STOP=1 -d knowledge_db -f grafana/recent_tickets.sql
psql -X -d knowledge_db -c "SET password_encryption = 'scram-sha-256'" -c '\password nexus_grafana'
```

The [views](https://www.postgresql.org/docs/18/sql-createview.html) use the owner's table privileges. Grafana has SELECT access to `overview`, `department_tickets`, `daily` and `recent_tickets`. PostgreSQL enforces the five-column, 20-ticket limit even for custom queries. The reader cannot access raw application tables, the private workflow view, question text, user or session IDs, or credentials. Limit dashboard and data source access to operators who may see ticket IDs across sessions.

### 2. Verify permissions and counts

```sh
# Expect a password-required failure. Repeat with -h ::1 and with no -h for the socket.
env -u PGPASSWORD PGPASSFILE=/dev/null psql -X -w -h 127.0.0.1 -U nexus_grafana -d knowledge_db -c 'SELECT 1'
# Expect six true balances, five ticket columns, four SELECT grants and zero unexpected privileges.
psql -X -W -h 127.0.0.1 -U nexus_grafana -d knowledge_db -v ON_ERROR_STOP=1 -f grafana/verify.sql
# Confirm the existing application role and pgvector still work.
.venv/bin/python -m app.database.connection
```

On the configured Mac the reader password is in the owner-only file `~/.config/nexus-grafana/postgres-password`. Use it only for the reader prompt. Keep the entire private directory outside Git.

### 3. Configure Grafana and import

Follow the [Homebrew installation instructions](https://grafana.com/docs/grafana/latest/setup-grafana/installation/mac/). On a fresh install, set `http_addr = 127.0.0.1` in the `[server]` section of `$(brew --prefix)/etc/grafana/grafana.ini` before starting the service. Set a private admin password. For Grafana 13.2+ the [PostgreSQL plugin](https://grafana.com/docs/grafana/latest/datasources/postgres/) is distributed separately and may already be present.

```sh
brew install grafana
# If the PostgreSQL plugin is missing on Grafana 13.2+
grafana cli --homepath "$(brew --prefix grafana)/share/grafana" \
  --pluginsDir "$(brew --prefix)/var/lib/grafana/plugins" plugins install grafana-postgresql-datasource
# Check the loopback binding and admin settings first.
brew services start grafana
open http://127.0.0.1:3000
```

In **Connections → Data sources**, add [PostgreSQL](https://grafana.com/docs/grafana/latest/datasources/postgres/configure/). Choose **Save & test** after entering these settings.

| Field | Value |
|---|---|
| Name | Nexus Analytics |
| Host and database | `127.0.0.1:5432` and `knowledge_db` |
| User and password | `nexus_grafana` and its own password in the secure password field |
| PostgreSQL and TLS | PostgreSQL 18, TimescaleDB off. SSL disabled for local loopback only. Use verified TLS remotely. |
| Pool | 3 open, 1 idle, 3600 seconds lifetime |

Use **Dashboards → New → [Import](https://grafana.com/docs/grafana/latest/dashboards/build-dashboards/import-dashboards/)**, upload [nexus.json](nexus.json), select **Nexus Analytics**, then import. Match the cards to `verify.sql`. A zero for a stage means there are no accepted answers at that stage.

## Rollback

1. Remove the **Nexus · AI resolutions and support** dashboard and **Nexus Analytics** data source in Grafana. Stop this dedicated service with `brew services stop grafana`. If Grafana is shared, coordinate before stopping it.
2. While SCRAM is still enforced, remove only the reporting objects as the database administrator in `knowledge_db`. If another object depends on them, stop and investigate. Avoid `CASCADE`.

```sql
BEGIN;
DROP VIEW IF EXISTS nexus_analytics.recent_tickets;
DROP VIEW nexus_analytics.daily, nexus_analytics.department_tickets, nexus_analytics.overview;
DROP VIEW nexus_analytics._outcomes;
REVOKE USAGE ON SCHEMA nexus_analytics FROM nexus_grafana;
DROP SCHEMA nexus_analytics;
REVOKE CONNECT ON DATABASE knowledge_db FROM nexus_grafana;
DROP ROLE nexus_grafana;
COMMIT;
```

3. Confirm the role is gone before removing its SCRAM rules. Compare the active `pg_hba.conf` to the adjacent `.before-nexus-grafana-*` backup. Restore the backup only if the new block is the sole change. Otherwise remove just the marked block. Recheck `pg_hba_file_rules`, run `SELECT pg_reload_conf();` and rerun `.venv/bin/python -m app.database.connection`. No database restart is required.
4. On the configured Mac, Grafana's original configuration is `$(brew --prefix)/etc/grafana/grafana.ini.before-nexus`. Preserve the private Grafana secret key while any encrypted Grafana data depends on it. Restore the prior configuration only when retiring this dedicated setup, taking care to preserve later edits. Retire unused private credentials separately.
