# Local operations

## Start and inspect

Use Docker Engine and Compose on Linux. A running host Ollama instance with `llama3.2:1b` supports live local inference. The Compose stack never pulls an Ollama container or a model. The included app images use pinned Python, Node builder, and nginx bases. The runtime images apply OS updates from the signed Alpine 3.24 repository at build time. [Verified package inventory and scan](SECURITY.md)

```bash
install -d -m 700 .agentguard/docker-data
export AGENTGUARD_UID="$(id -u)" AGENTGUARD_GID="$(id -g)"
docker compose up --build -d --wait
docker compose ps
curl -fsS http://127.0.0.1:18080/health
docker compose logs --tail=100 api dashboard
docker stats --no-stream agentguard-api-1 agentguard-dashboard-1
```

Dashboard `127.0.0.1:18080`, API `127.0.0.1:18000`, and host Ollama `127.0.0.1:11434` use distinct loopback ports. No Docker port publications are configured. The Compose default SQLite location is `.agentguard/docker-data/traces.sqlite3`. Use the host UID/GID owning the data directory. The database must be a regular file with owner-only mode, and its directory must allow SQLite to create WAL files.

```bash
docker compose build
docker compose restart
docker compose stop
docker compose start
```

The API runs one worker with a concurrency bound of 32, a 256 KiB POST body ceiling, and existing request/model budgets. nginx has the same configured body size and a local proxy timeout covering the maximum provider timeout. Compose shuts nginx down gracefully and gives the API up to 25 seconds to drain. Both containers use `unless-stopped` restart behavior.

## Backup and restore

SQLite's online backup API makes a coherent copy while writers use WAL. Keep snapshots private. Both commands below fail if the target exists. When restoring into a running deployment, stop it first and start it against a new filename.

```bash
install -d -m 700 .agentguard/backups
.venv/bin/python tools/sqlite_backup.py .agentguard/docker-data/traces.sqlite3 .agentguard/backups/review.sqlite3
.venv/bin/python tools/sqlite_backup.py .agentguard/backups/review.sqlite3 .agentguard/docker-data/restored.sqlite3
docker compose stop
AGENTGUARD_SQLITE_FILE=restored.sqlite3 docker compose up -d --wait
```

A host deployment can be snapshotted from `.agentguard/phase2.sqlite3` in the same way. A restored database contains its gateway reservation state at backup time. Use restored snapshots for read-only evidence or local inference. Continue cloud work only from the single current operational ledger.

## Optional Groq access

The default stack does not pass a Groq key. To opt in, verify the organization is on the Free plan, place the key in an owner-readable local file outside the repository, and point both host and container applications to the same operational SQLite file. Stop any redundant inference processes first. The mounted Docker secret's path is configured through the environment, and the key content is read by the backend.

```bash
export AGENTGUARD_DATA_DIR=./.agentguard AGENTGUARD_SQLITE_FILE=phase2.sqlite3
export AGENTGUARD_GROQ_SECRET_PATH=/path/to/owner-readable-key-file
docker compose -f compose.yaml -f compose.groq.yaml up -d --wait
```

Use the same Compose file arguments to inspect or stop the optional stack. Docker Compose file-backed secrets remain host files and must be protected by permissions. The bind mount and the Docker daemon are administrative trust boundaries. Actual expenditure and estimated equivalent cost are separate metrics.

## Public exposure boundary

This deployment is for a trusted local user. Browser CORS restrictions, host allowlisting, body limits and local quotas complement loopback listeners. They are not user authentication. A publicly reachable version would need authentication, authorization, isolated tenants and tool state, a hardened edge proxy, secret management, abuse controls, and separate security review. Host networking here trades network namespace isolation for access to the pre-existing loopback Ollama service.
