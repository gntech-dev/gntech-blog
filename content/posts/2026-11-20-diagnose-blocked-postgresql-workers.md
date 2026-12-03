---
title: Find and Resolve PostgreSQL Lock Waits Without Restarting the Server
description: Use native PostgreSQL activity and blocker queries to identify the owning transaction, choose a controlled
  intervention, and verify application progress.
date: 2026-11-20 06:00:00-04:00
draft: false
ShowToc: true
tags:
- postgresql
- troubleshooting
- operations
- homelab
keywords:
- pg_blocking_pids
- PostgreSQL blocked worker
- idle in transaction
- transaction age
summary: Use native PostgreSQL activity and blocker queries to identify the owning transaction, choose a controlled
  intervention, and verify application progress.
cover:
  image: /images/posts/postgresql-blocker/featured.webp
  alt: A brass magnifying glass and padlock beside glowing blue tiles on a warmly lit homelab desk.
  caption: AI-generated conceptual editorial artwork; not a database diagram.
  relative: false
lastmod: '2026-12-03T10:00:00-04:00'
---

A slow database request is not always a slow query. It may be waiting for another transaction to release a lock. Restarting PostgreSQL discards useful evidence and interrupts unrelated applications. Begin by identifying the waiting backend and the transaction blocking it.

This is an operational troubleshooting procedure for an existing PostgreSQL server. Queries target PostgreSQL 17's documented interfaces and also need checking against your deployed version. You need `psql` access to the affected database and permission to inspect other sessions. Read-only diagnosis comes first; cancellation or termination is a separate decision by the application's owner.

**Preparation:** queries were reviewed against PostgreSQL documentation, not executed against your server. The optional reproduction uses only its own disposable table. No session termination or production change has been performed.

## Establish the observation session

Connect through your existing secured administration path, using a PostgreSQL service definition or normal password prompt rather than a password in a command-line URL. On a native host, an administrator may use `sudo -u postgres psql -d appdb`; for a container use its appropriate exec/role configuration.

Run:

```sql
SELECT version();
SELECT current_database(), current_user, pg_backend_pid();
SHOW statement_timeout;
SHOW lock_timeout;
```

For a dedicated observer, an administrator can grant `pg_read_all_stats` to an existing monitoring login. This exposes activity information that can include sensitive query text; keep access narrow. It does not grant authority to terminate arbitrary sessions. Use an autocommit observer session so a long monitoring transaction does not hold a stale view.

In psql, enable timing and expanded display when useful:

```text
\timing on
\x auto
```

## Identify actual lock waits

```sql
SELECT pid, usename, application_name, client_addr,
       state, wait_event_type, wait_event,
       now() - xact_start AS transaction_age,
       now() - query_start AS query_age,
       pg_blocking_pids(pid) AS blocker_pids,
       left(query, 240) AS query_excerpt
FROM pg_stat_activity
WHERE datname = current_database()
  AND backend_type = 'client backend'
  AND pid <> pg_backend_pid()
  AND (wait_event_type = 'Lock' OR cardinality(pg_blocking_pids(pid)) > 0)
ORDER BY xact_start NULLS LAST;
```

A nonempty blocker list gives you a concrete starting point. `active` can mean a statement is still running while waiting; it is not proof that the CPU is doing useful work. An empty result means this query did not observe a lock wait at that moment. The delay might instead involve I/O, CPU, connection limits, application code or a wait that already ended.

Do not paste raw query text into a public issue. It may contain customer data or tokens. Record a redacted excerpt, backend identity and timestamps.

## Join waiters to their blockers

```sql
SELECT waiting.pid AS waiting_pid,
       waiting.application_name AS waiting_app,
       now() - waiting.query_start AS waiting_for,
       blocker.pid AS blocker_pid,
       blocker.usename AS blocker_user,
       blocker.application_name AS blocker_app,
       blocker.state AS blocker_state,
       now() - blocker.xact_start AS blocker_transaction_age,
       left(blocker.query, 240) AS blocker_query_excerpt
FROM pg_stat_activity AS waiting
CROSS JOIN LATERAL unnest(pg_blocking_pids(waiting.pid)) AS b(pid)
LEFT JOIN pg_stat_activity AS blocker ON blocker.pid = b.pid
WHERE waiting.datname = current_database()
ORDER BY waiting.query_start;
```

The left join preserves a wait relation even if a backend ends between observations. A blocker may itself be blocked; follow the chain rather than acting on the first row. Parallel workers or prepared transactions can require additional investigation; a missing matching backend row is not permission to guess a PID.

An `idle in transaction` blocker is especially useful evidence: its client has stopped issuing SQL while the transaction can still hold locks. The displayed query may be its last statement, not an instruction currently executing. Find the application owner and the logical request before choosing an action.

## Choose the smallest appropriate intervention

| Situation | Preferred response |
|---|---|
| Expected short transaction | Observe within the service's latency budget; avoid interrupting correct work |
| Forgotten interactive transaction | Ask its operator to commit or roll back intentionally |
| Broken application transaction | Have the owner close/roll back that transaction and fix its lifecycle |
| Excessively long statement | Consider cancellation with owner approval and observe the resulting transaction state |
| Unresponsive blocking session | Consider terminating that specific connection only after assessing rollback and retry impact |

Cancellation requests the current statement to stop. It does not close an idle transaction or guarantee all locks are released. Termination disconnects the session and causes its uncommitted work to roll back, but the application may reconnect and repeat the same problem. Neither should be issued automatically by an age-only query.

If the owner approves an intervention, recheck PID, user, application, backend start time and blocker relationship immediately beforehand. PostgreSQL reuses PIDs over time. Execute one consciously selected action through your privileged administrator session:

```sql
-- Replace 12345 only after rechecking the intended session.
SELECT pg_cancel_backend(12345);
```

If cancellation is inappropriate or insufficient and the owner authorizes disconnecting that session, `pg_terminate_backend(12345)` is the stronger alternative. Record the choice and impact. A true return value indicates the signal request, not proof that the business workflow completed correctly.

## Verify application progress, not merely an empty blocker report

Repeat the relationship query, check that the waiting request completed or returned its actual error, and perform the application's read-only acceptance operation. A timeout can end the wait by failing the request, leaving no blockers but no successful business result.

Check the application logs for `55P03` lock errors, `40P01` deadlock detection and timeouts. A lock wait behind a long transaction is different from a deadlock cycle. PostgreSQL breaks a detected deadlock by aborting one transaction; the application must roll back and, where appropriate, retry the complete logical transaction. Do not blindly replay only the last SQL statement or assume every error is retryable.

Preserve a short incident record: waiting/blocker identities, transaction age, SQLSTATE, owner decision, exact action, final request outcome and preventive change. Keep detailed sensitive SQL in restricted incident storage.

## Optional: reproduce the diagnosis on a disposable database

Use a lab database you own, not a shared application schema. Create a small table:

```sql
CREATE TABLE lock_wait_demo (id integer PRIMARY KEY, value integer NOT NULL);
INSERT INTO lock_wait_demo VALUES (1, 0);
```

In terminal A, leave this transaction open:

```sql
BEGIN;
UPDATE lock_wait_demo SET value = value + 1 WHERE id = 1;
```

In terminal B:

```sql
SET lock_timeout = '60s';
UPDATE lock_wait_demo SET value = value + 10 WHERE id = 1;
```

In a third observer session, run the blocker queries. Require B's PID to identify A as its blocker. Within the sixty-second window, run `ROLLBACK;` in A. B should then complete with `UPDATE 1`. Query the table and require value 10: A's uncommitted increment was undone and B's update committed.

If B timed out first, record that error and rerun the lab; the expected value is no longer the same acceptance path. After both sessions are out of transactions, remove only the disposable `lock_wait_demo` table. This reproduction needs no custom queue, worker or retry framework.

## Prevent recurrence at the application boundary

Keep transactions short, avoid waiting for external HTTP calls inside them, and use consistent lock ordering. Choose statement, lock and idle-transaction timeouts deliberately for the workload; they control different boundaries and may turn a wait into a user-visible error. Roll out such settings through normal application testing rather than applying a global timeout during an incident.

For recurring problems, correlate `application_name`, request IDs in application logs and transaction lifetimes. Fix the transaction owner or connection-pool lifecycle before increasing retry budgets or database resources.

## Official references

- [Activity views and visibility](https://www.postgresql.org/docs/17/monitoring-stats.html)
- [Blocking and backend-control functions](https://www.postgresql.org/docs/17/functions-admin.html)
- [Locks and deadlock behavior](https://www.postgresql.org/docs/17/explicit-locking.html)
- [Predefined observer roles](https://www.postgresql.org/docs/17/predefined-roles.html)
- [Statement, lock and idle transaction timeouts](https://www.postgresql.org/docs/17/runtime-config-client.html)
