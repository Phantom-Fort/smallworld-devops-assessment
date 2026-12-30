# SmallWorld — DevOps & Cybersecurity Engineer Practical Assessment

A Django REST API that accepts a processing request, queues it with Celery and
Redis, and lets the submitting user check its status. The service is packaged
with Docker Compose, tested in CI, and modelled in Terraform as a security-focused
AWS deployment.

**Author:** Ayomiposi Ayoola

---

## 1. Observation from using SmallWorld

I used SmallWorld only as a regular user — I did not run security testing, inspect
APIs, or attempt anything beyond normal account use. The feature I spent the most
time with was **liking posts on the Android app**. Scrolling felt smooth and the
application speed was commendable. One interaction detail stood out: to like a
post I first had to open the post and then tap the like icon; from the feed, I
would have expected a long-press to like it directly (using X as a reference).

That interaction also pointed me at the concern I would prioritise: **rate
limiting and abuse controls on likes and other write actions**. This is a
suggestion rather than a finding — I did not test the server-side behaviour. A
social platform exposes a cheap, high-volume write path here, so weak limits
invite like-spam, inflated engagement and automated accounts, while the same
endpoint should also enforce one like per account per post. What I would monitor
or check is **like/write requests per account and per IP, the 429 rate, duplicate
or rejected like attempts, like-endpoint latency and error rate, and sudden spikes
in engagement from new accounts**, and I would verify these in staging rather
than assuming the client behaviour reflects the server controls.

---

## 2. Architecture

Security is layered: edge filtering, authentication/authorisation, rate limiting,
private networking, secrets injection, structured logging with parsed metrics, and
redundancy at every stateful component.

```mermaid
flowchart TB
    Client["Client<br/>HTTPS · bearer token"]

    subgraph Edge["Edge — public subnets, 2 AZs"]
        WAF["AWS WAF<br/>per-IP rate limit · managed rules · logs"]
        ALB["ALB<br/>TLS 1.2+ · health checks · access logs"]
        WAF --> ALB
    end

    subgraph App["Private app subnets — 2 AZs"]
        API["ECS Fargate: API (≥2)<br/>Token auth · owner-scoped queries<br/>DRF throttle (Redis) · validation"]
        WORKER["ECS Fargate: Worker (≥2)<br/>Celery acks_late · retries<br/>idempotent by task ID"]
    end

    subgraph Data["Private data subnets — 2 AZs"]
        REDIS[("ElastiCache Redis<br/>primary + replica · Multi-AZ<br/>TLS + auth token · snapshots")]
        RDS[("RDS Postgres Multi-AZ<br/>backups + PITR<br/>source of truth")]
    end

    subgraph Obs["Observability"]
        CW["CloudWatch Logs<br/>JSON app logs · WAF · VPC Flow"]
        METRIC["Metric filters + alarms<br/>ownership denials · errors · 5xx"]
        S3["S3 — versioned, encrypted<br/>ALB access logs · CloudTrail"]
        SNS["SNS → on-call"]
    end

    SM["Secrets Manager<br/>DB, Redis, Django secrets"]
    GH["GitHub Actions OIDC<br/>short-lived deploy role"]

    Client -->|"HTTPS"| WAF
    ALB -->|":8000 private"| API
    API -->|"persist first"| RDS
    API -->|"enqueue + throttle cache"| REDIS
    WORKER -->|"consume"| REDIS
    WORKER -->|"update status"| RDS
    API -->|"JSON logs"| CW
    WORKER -->|"JSON logs"| CW
    WAF -->|"logs"| CW
    CW --> METRIC --> SNS
    ALB -->|"access logs"| S3
    SM -.->|"execution role injects<br/>secrets at runtime"| API
    SM -.-> WORKER
    GH -.->|"ECR push + ECS deploy"| ALB
```

<details>
<summary>Plain-text version of the same diagram</summary>

```
                    ┌────────────────────────────┐
                    │          Client            │
                    │  HTTPS :443 · bearer token │
                    └─────────────┬──────────────┘
                                  │
                    ┌─────────────▼──────────────┐
                    │        AWS WAF             │
                    │ rate-based rule per IP     │
                    │ managed rule groups        │
                    │ logs → CloudWatch          │
                    └─────────────┬──────────────┘
                                  │
                    ┌─────────────▼──────────────┐
                    │  ALB (public, 2 AZs)       │
                    │ TLS 1.2+ · health checks   │
                    │ access logs → S3           │
                    └─────────────┬──────────────┘
                                  │ private subnets :8000
┌─────────────────────────────────▼───────────────────────────────────────┐
│                  Private app subnets (2 AZs)                            │
│                                                                         │
│  ┌────────────────────────────┐      ┌────────────────────────────┐     │
│  │ ECS Fargate: API (>=2)     │      │ ECS Fargate: Worker (>=2)  │     │
│  │ Django REST Framework      │      │ Celery                     │     │
│  │                            │      │                            │     │
│  │ 1. Authenticate (token)    │      │ acks_late                  │     │
│  │ 2. Authorize by owner      │      │ retries + backoff          │     │
│  │ 3. Throttle per user/IP    │      │ idempotent by task ID      │     │
│  │ 4. Validate input          │      │ JSON-only serializer       │     │
│  │ 5. Persist, enqueue, 202   │      │ structured JSON logs       │     │
│  └───────┬─────────────┬──────┘      └─────────────┬──────────────┘     │
└──────────┼─────────────┼───────────────────────────┼────────────────────┘
           │             │                           │
           │        ┌────▼──────────────┐            │
           │        │ Redis ElastiCache │◄───────────┘
           │        │ primary + replica │
           │        │ Multi-AZ failover │
           │        │ TLS + AUTH token  │
           │        │ daily snapshots   │
           │        │ private subnets   │
           │        │ SG ← tasks SG     │
           │        └────┬──────────────┘
           │             │
           │        ┌────▼──────────────┐
           └───────►│ RDS Postgres      │
                    │ Multi-AZ          │
                    │ automated backups │
                    │ PITR (7 days)     │
                    │ source of truth   │
                    │ task + audit rows │
                    └────┬──────────────┘
                         │
     all services ── structured JSON logs (stdout → awslogs) ──┐
                                                              ▼
              ┌──────────────────────────────────────────────────────┐
              │  CloudWatch Logs  (central collection)               │
              │  API · worker · WAF · VPC Flow Logs                  │
              │  S3: ALB access logs · CloudTrail (validated)        │
              └───────────────────────────┬──────────────────────────┘
                                          │ metric filters on JSON events
              ┌───────────────────────────▼──────────────────────────┐
              │  Parsing / detection                                 │
              │  · auth.ownership_denied → OwnershipDenied metric    │
              │  · level=error → AppErrors metric                    │
              │  · ALB 5xx / unhealthy targets                       │
              │  · WAF blocks · CloudTrail credential activity       │
              └───────────────────────────┬──────────────────────────┘
                                          │
              ┌───────────────────────────▼──────────────────────────┐
              │ Alarms → SNS → email / on-call                       │
              └──────────────────────────────────────────────────────┘

  Secrets & identity:
  Secrets Manager (DB/Redis/app secrets) ──execution role──► ECS task injection
  GitHub Actions OIDC ──short-lived role──► ECR push + ECS deploy
  No long-lived AWS keys · no wildcard IAM actions on app resources
```

</details>

**Request lifecycle**

1. WAF blocks abusive traffic before compute; ALB terminates TLS.
2. DRF TokenAuthentication verifies the bearer token; failures return 401.
3. Queryset scoping restricts every task read to `request.user`; other users get 404.
4. DRF `ScopedRateThrottle` uses the shared Redis cache; abuse returns 429.
5. Input is validated by a serializer.
6. The task row is **committed to Postgres before** the Celery message is sent.
7. The worker processes the task idempotently, retries with backoff and records
   `SUCCESS` or `FAILURE`; structured JSON logs record each step.

### Resilience and "nothing is lost"

- **Postgres is the source of truth.** A row exists before queuing; Redis loss
  cannot erase the record of accepted work. RDS is Multi-AZ with 7-day backups and
  PITR. Known gap: if Redis loses a queued message, the row stays `PENDING`; nothing
  re-queues it automatically yet (a scheduled sweep of old `PENDING` rows is the fix).
- **A Redis outage degrades, not breaks.** Submissions return 503, status reads keep
  working from Postgres, and app throttles fail open (the WAF limit still applies).
- **Redis is not a single point of failure.** Replication group with 2 nodes,
  automatic failover, Multi-AZ, daily snapshots. (AOF is used in local Compose only;
  ElastiCache does not support it on this engine version.)
- **Tasks are idempotent.** Redelivery skips already-successful tasks; `acks_late`
  re-queues work if a worker dies; failures retry and finally stay visible as
  `FAILURE` in Postgres.
- **Multi-AZ everywhere.** Two private app subnets, two NAT gateways, tasks spread
  across AZs, ALB across public subnets, RDS and Redis replicated.
- **Deployments self-heal.** ECS circuit breaker rolls back failed deployments;
  immutable ECR tags allow redeploying a known-good image.

---

## 3. Repository layout

```
api/                     Django app: models, serializers, views, task, middleware, tests
config/                  settings, celery app, URLs, JSON log formatter
scripts/                 deploy_ecs.sh, rollback_ecs.sh
.github/workflows/       ci.yml (test → scan → push → gated deploy), rollback.yml
infra/terraform/         VPC, ALB+WAF, ECS, ECR, Redis, RDS, IAM, secrets, logging
Dockerfile               multi-stage, non-root runtime image
docker-compose.yml       api · worker · redis · postgres (separate services)
.env.example             placeholder environment values
requirements.txt         pinned dependencies
```

---

## 4. Running locally (Docker Compose)

Prerequisites: Docker Engine with Compose v2.

```bash
cp .env.example .env
# Edit .env and replace every placeholder. Generate values with:
#   openssl rand -hex 32
docker compose up -d --build
docker compose ps
```

Services: `api` (gunicorn, port bound to `127.0.0.1:8000` only), `worker`
(Celery), `redis` (no host port, password + AOF), `db` (Postgres, no host port).
Both app containers run as the non-root `app` user with a read-only root
filesystem, `cap_drop: ALL`, `no-new-privileges` and a tmpfs `/tmp`.

Create a user and an API token:

```bash
docker compose exec api python manage.py createsuperuser --username demo
docker compose exec api python manage.py drf_create_token demo
```

`drf_create_token` prints the token. Then exercise the API:

```bash
TOKEN=<token from above>
API=http://127.0.0.1:8000

# Health check (unauthenticated)
curl $API/api/health/

# Submit a task (202 + task_id)
curl -X POST $API/api/process/ \
  -H "Authorization: Token $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"email":"person@example.com","message":"Please process this synthetic message."}'

# Check status (use the returned task_id)
curl $API/api/status/<task_id>/ -H "Authorization: Token $TOKEN"

# View structured JSON logs
docker compose logs api worker --since=5m
```

Verified locally: submit returns 202 with a task ID; status moves `PENDING` →
`SUCCESS` with deterministic synthetic output; a second user gets 404 for another
user's task; the 21st submission within a minute returns 429; `docker compose port
redis 6379` shows no published port. Stop with `docker compose down` (add `-v` to
remove data volumes).

---

## 5. API reference

All endpoints except the health check require `Authorization: Token <token>`.

| Method | Path | Purpose | Responses |
|---|---|---|---|
| GET | `/api/health/` | Liveness probe (does not check Postgres or Redis) | 200 `{"status":"ok"}` |
| POST | `/api/process/` | Validate + queue task | 202 task_id · 400 invalid · 401 unauthenticated · 429 throttled · 503 queue unavailable |
| GET | `/api/status/<uuid>/` | Task status for its owner | 200 status/result · 401 unauthenticated · 404 unknown or not owned · 429 throttled |

`POST /api/process/` payload: `{"email": "<valid email>", "message": "<1–2000 chars>"}`.
Success response:

```json
{"task_id": "<uuid>", "status": "PENDING", "status_url": "/api/status/<uuid>/"}
```

`GET /api/status/<uuid>/` returns `task_id`, `status`
(`PENDING|STARTED|SUCCESS|FAILURE`), `result`, `error`, `created_at`,
`updated_at` — never the submitted email or message.

Celery/Redis processing is simulated locally: the task computes deterministic
synthetic output (word/character counts, checksum, reference UUID) with a short
sleep, so there are no external dependencies.

---

## 6. Automated tests

No Redis or Postgres is needed: `manage.py test` automatically selects
`config.settings_test` (SQLite in memory, eager Celery, local-memory cache).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py test --settings=config.settings_test -v 2
```

18 tests pass, covering:

- **Invalid input** — missing fields, malformed email, blank/oversized message,
  empty body → 400 and no task created.
- **Successful submission** — 202 + task ID, row persisted with owner, worker
  completes eagerly, status endpoint returns `SUCCESS` and result; response shape
  does not leak email/message.
- **Authentication** — unauthenticated submit/status → 401.
- **Task ownership (required test)** —
  `test_second_user_cannot_view_someone_elses_task`: Alice submits a task, Bob
  requests Alice's status URL and receives 404 (not 403, so IDs cannot be probed);
  `test_owner_can_only_see_own_tasks` checks both directions.
- **Unknown task IDs** → 404.
- **Rate limiting** — third request under a 2/min override returns 429.
- **Idempotency** — processing the same task twice returns the same result.
- **Health check host handling** — private IP Host accepted for `/api/health/`
  only, with production-like `ALLOWED_HOSTS`; other paths still reject unknown hosts.
- **Failure handling** — a Redis outage gives 503 on submit and 200 on status;
  processing errors are retried, then recorded as `FAILURE`.
- **Production settings** — Celery starts with TLS Redis and verifies certificates;
  the admin is off; `X-Forwarded-For` is trusted only from known proxies.

CI runs `python manage.py test --settings=config.settings_test -v 2` on every
push and pull request.

---

## 7. Security

### Authentication

DRF `TokenAuthentication` is the default; every endpoint except `/api/health/`
requires `IsAuthenticated`, so an unknown/missing/invalid token returns 401.
Tokens are created with `manage.py drf_create_token`. Token auth was chosen for
clarity and easy verification; DRF tokens are stored in the database and do not
expire by default, so for a production user base I would move to short-lived
JWTs/OIDC (or expiring, rotated tokens) and add token revocation/rotation
endpoints.

### Authorization and task ownership

`TaskStatusView` queries `ProcessingTask.objects.filter(pk=task_id, owner=request.user)`.
A task owned by someone else returns the same 404 as a non-existent task, so task
IDs cannot be enumerated for existence; the attempt is still logged as
`auth.ownership_denied` for monitoring. Automated coverage:
`test_second_user_cannot_view_someone_elses_task` and
`test_owner_can_only_see_own_tasks` in `api/tests.py`.

### Rate limits

- Edge: AWS WAF rate-based rule (2000 requests / 5 minutes per IP) plus AWS managed
  rule groups, associated with the ALB.
- Application: DRF `ScopedRateThrottle` with scopes `process` (default 20/min) and
  `status` (default 120/min), backed by the **shared Redis cache** so counters are
  consistent across gunicorn workers and ECS tasks (verified after finding the
  default LocMemCache gave per-process counters).

### Redis privacy

- **Local Compose:** Redis publishes no host port; it is reachable only on the
  internal Compose network, requires a password (`--requirepass`), persists with
  AOF, and health checks use `REDISCLI_AUTH`.
- **AWS:** ElastiCache lives in private subnets with no public endpoint.
  Its security group accepts 6379 **only from the ECS tasks security group**.
  Encryption in transit (TLS, `rediss://`) and at rest are on, an auth token is
  required, and Multi-AZ automatic failover is enabled. Terraform never prints
  the token; it is injected from Secrets Manager at runtime.

### AWS permissions and secrets

- **Secrets:** Django `SECRET_KEY`, Postgres password and Redis auth token are
  generated by Terraform and stored in Secrets Manager. ECS container definitions
  reference secret keys (`valueFrom`), so values are injected at task start and
  never appear in task definitions, images or this repository.
- **Least-privilege IAM:** separate ECS execution role (managed ECR/logs policy
  plus `secretsmanager:GetSecretValue` on only this stack's secret) and task role
  (no AWS permissions attached, because the app calls no AWS APIs). No wildcard
  actions on application resources.
- **CI credentials:** GitHub Actions uses OIDC federation, not long-lived access
  keys, with two roles. The *build* role trusts only this repository's `main` branch
  and can only push to this stack's ECR repository. The *deploy* role trusts only the
  `production` environment, so it needs the reviewer's approval; it can roll only this
  stack's services and pass only the two stack task roles to `ecs-tasks.amazonaws.com`.
- **Other controls:** ECR immutable tags + scan on push; ALB drops invalid header
  fields; TLS 1.2+ policy when a certificate is supplied; S3 buckets for logs and
  CloudTrail block all public access, use SSE and versioning (CloudTrail also has
  log-file validation); CloudTrail is multi-region; VPC flow logs are enabled;
  Django security headers/HSTS/SSL redirect are on when `DJANGO_DEBUG=False`.
  Logs whitelist fields and never include request bodies, tokens or secrets.
- **State:** Terraform state contains generated secrets; use an encrypted,
  access-controlled remote backend with locking (`backend.tf.example`).

### Investigating and containing unexpected activity involving a deployment credential

- **Investigate:** identify the credential from CloudTrail/GuardDuty (role/access
  key, source IP, user agent, API calls such as ECR push, `ecs:RegisterTaskDefinition`,
  `ecs:UpdateService`, IAM changes) and correlate the first anomalous call with CI
  runs and the recent release. Determine the blast radius — which images were
  pushed, task definitions or services changed, and any secrets or logs accessed.
- **Contain:** disable the access key or revoke role sessions immediately
  (e.g. apply an AWSRevokeOlderSessions deny or remove the OIDC trust), pause the
  deploy workflow, rotate every secret reachable by that credential (app secret,
  DB/Redis credentials) and redeploy with the new values, and block abusive source
  IPs at WAF if applicable.
- **Preserve:** do not delete tasks, roles or logs. Export CloudTrail events,
  CloudWatch API/worker logs, WAF logs, ALB access logs and VPC flow logs to a
  restricted forensic S3 prefix and record timestamps and account IDs. Existing
  CloudTrail objects are already versioned in S3 with log-file validation.

### Additional security recommendations (prioritised)

The list below covers the wider set of controls I would apply to this service.
Some are already implemented here; the rest are the next steps I would take
before exposing it to real users.

| Area | Recommendation | In this repo |
|---|---|---|
| User authentication | Move from non-expiring DRF tokens to short-lived JWTs/OIDC access + refresh tokens with revocation, rotation and optional MFA; enforce lockout/velocity checks on login and password reset | Recommended |
| Admin surface | Keep `/admin/` off the public internet (allow-list via ALB/WAF, VPN or SSO) or disable it where not needed; enforce MFA on any human admin accounts | Implemented: `/admin/` is off unless `DJANGO_ENABLE_ADMIN=True` |
| Authorization | Keep every queryset owner-scoped and add object-level tests for each new endpoint; avoid returning 403 where 404 prevents ID enumeration | Implemented (owner-scoped, 404, tests) |
| Rate limiting | Combine WAF per-IP rules, bot control and edge rules with DRF per-scope throttles; add per-account limits on write actions such as post/like/comment (not just per IP, which shared NAT defeats) | Partly implemented (WAF + DRF Redis throttles) |
| Input handling | Cap request body size at the edge, reject unexpected content types, validate with serializers, enable DRF/SQL-injection-safe ORM usage and never concatenate queries | Partly implemented (validation; add body-size limit at ALB/app) |
| Transport and headers | ACM certificate with HTTP→HTTPS redirect only, TLS 1.2+ policy, HSTS, secure cookies, `SECURE_CONTENT_TYPE_NOSNIFF`, frame denial | Implemented when `certificate_arn` is set and `DJANGO_DEBUG=False` |
| Network isolation | VPC endpoints for ECR, Secrets Manager, CloudWatch Logs and S3; replace 0.0.0.0/0:443 egress from tasks with those endpoints; keep all data stores in private subnets with SG allow-lists | Partly implemented (private subnets, SG allow-lists; add VPC endpoints) |
| Redis hardening | Private subnets, TLS (`rediss://`), AUTH token, at-rest encryption, Multi-AZ failover, snapshots, restricted command set/ACLs, scheduled auth-token rotation | Implemented except ACLs/token rotation |
| Database hardening | Multi-AZ, storage encryption, automated backups + PITR, deletion protection, non-public endpoint, separate lower-privilege application DB user, `pgAudit`/log export, scheduled credential rotation; evaluate RDS IAM auth | Mostly implemented (add rotation, limited DB role, pgAudit) |
| Secrets management | No secrets in code/images/task definitions; inject from Secrets Manager at runtime; rotation schedule; mask CI variables; encrypted locked Terraform state | Implemented except rotation schedule and remote state backend |
| IAM least privilege | Separate execution/task roles, no attached policy on the task role, scoped `secretsmanager:GetSecretValue`, `iam:PassRole` conditioned to ECS, OIDC role narrowed to one repo/environment; avoid wildcard resources where the API permits narrowing | Implemented |
| CI/CD supply chain | OIDC instead of long-lived keys, immutable image tags, vulnerability scan before push, Dependabot updates, `pip-audit`, secret scanning + push protection, CodeQL/SAST, branch protection and signed commits, required review on `production` environment | Partly implemented (OIDC, immutable tags, Trivy, Dependabot config; add pip-audit/CodeQL/branch protection) |
| Detection | GuardDuty, Security Hub, IAM Access Analyzer; CloudTrail alarms for root login, IAM policy changes, access-key creation, CloudTrail changes, S3 policy changes, failed logins; WAF and ECR scan-finding alerts | Partly implemented (CloudTrail, VPC flow logs, JSON metric alarms; add GuardDuty and trail metric alarms) |
| Log protection | Central log archive in S3 with Object Lock/versioning for CloudTrail, ALB and application exports; restrict write/delete on log buckets; alert on log-bucket policy changes; define retention per data class | Partly implemented (versioned/encrypted CloudTrail and log buckets; add Object Lock) |
| Application logging | Structured JSON only, whitelisted fields, never log bodies/tokens/secrets/PII; monitor 401/403/429, ownership denials, enqueue failures, task failures | Implemented |
| Container hardening | Non-root user, multi-stage slim image, read-only root filesystem, tmpfs `/tmp`, `cap_drop: ALL`, `no-new-privileges`, no shell/execute-command in ECS, minimal base image updates | Implemented in Compose; carry read-only rootfs/cap-drop into ECS task definitions |
| Resilience / recovery | Multi-AZ tasks, Redis and RDS; ALB health checks; ECS circuit breaker; backups + PITR; documented restore drill; backup-failure alarms; queue failure/retry alarms; horizontal autoscaling | Mostly implemented; add restore drills, backup alarms, autoscaling |
| Incident readiness | Documented incident response, credential-leak runbook, on-call escalation and contact list, tabletop exercises, post-incident reviews with owners | Partly implemented (README incident section; add runbook/on-call) |
| Privacy / data minimisation | Store only fields needed for the task, define retention/deletion for task rows and logs, avoid email/message in logs, review PII access | Implemented for status response and logs; add a retention policy for task rows |

---

## 8. Deployment, verification and rollback

### CI pipeline (`.github/workflows/ci.yml`)

1. **Test and validate** — runs the Django test suite, checks for missing migrations
   and validates the Terraform.
2. **Build, scan, push** — builds the image, scans it with Trivy (fails on
   fixable CRITICAL/HIGH), authenticates to AWS via OIDC, and on `main` pushes an
   immutable tag `sha-<full-commit-sha>` to ECR.
3. **Deploy to AWS production** — only on `main` pushes, only when repository
   variable `ENABLE_DEPLOY=true`, and gated by the GitHub **`production` environment**.

### Where a deployment is approved

Create the GitHub environment named `production` in repository settings and add
the required reviewer(s) under **Settings → Environments → production → Required
reviewers**. When the deploy job reaches that environment, the workflow run pauses
and the reviewer approves or rejects it in the Actions UI (Deployments section).
The deployment cannot proceed without that approval.

One-time GitHub configuration:

| Setting | Value |
|---|---|
| Secret `AWS_BUILD_ROLE_ARN` | `terraform output github_build_role_arn` |
| Secret `AWS_DEPLOY_ROLE_ARN` | `terraform output github_deploy_role_arn` |
| Variable `AWS_REGION` | e.g. `eu-west-1` |
| Variable `ECR_REPOSITORY` | `terraform output ecr_repository_url` |
| Variable `ENABLE_DEPLOY` | `true` when ready to deploy |
| Variable `ECS_CLUSTER` | `terraform output ecs_cluster_name` |
| Variable `ECS_API_SERVICE` | `terraform output ecs_api_service_name` |
| Variable `ECS_WORKER_SERVICE` | `terraform output ecs_worker_service_name` |
| Variable `PRIVATE_SUBNETS` | `terraform output private_subnet_ids` |
| Variable `ECS_TASKS_SECURITY_GROUP` | `terraform output ecs_tasks_security_group_id` |
| Variable `PRODUCTION_URL` | `https://<api domain or alb dns>` |

### What a deployment does (`scripts/deploy_ecs.sh`)

1. Registers new api and worker task definition revisions with the new image tag.
2. Runs Django migrations once as a one-off Fargate task with the **new** image;
   if migrations fail, services are not rolled.
3. Updates both ECS services, waits for `services-stable`, and fails the job if ECS
   rolled a service back to an older revision.
4. ECS deployment circuit breaker automatically rolls back a service whose tasks
   fail to stabilise. Terraform ignores task-definition drift so CI deployments
   are not reverted by the next `terraform apply`.

### Verifying a release

- `aws ecs describe-services` shows both services `ACTIVE`, `deployments` count 1,
  rollout `COMPLETED`, and the new task definition revision.
- `curl -s https://<host>/api/health/` returns `{"status":"ok"}` and an
  unauthenticated `/api/process/` returns 401.
- Submit a task with a valid token, poll `/api/status/<task_id>/` until `SUCCESS`,
  and confirm the result and timing.
- Watch CloudWatch Logs for the release (task started/completed, no
  `task.enqueue_failed`), check ALB target 5xx and unhealthy-host alarms, and
  confirm the migration task exited 0.
- Check `/api/status/` for another user's task returns 404 and the
  `auth.ownership_denied` metric/alarms behave as expected.

### Rolling back

- **Automatic:** ECS circuit breaker rolls back a failed deployment to the
  previous task definition revision.
- **Manual:** run the **Rollback deployment** workflow
  (`.github/workflows/rollback.yml`) with the previous image tag
  (`sha-<previous-commit>`), which calls `scripts/rollback_ecs.sh` →
  `deploy_ecs.sh` and goes through the same `production` approval. Alternatively,
  `aws ecs update-service --cluster <cluster> --service <service> --task-definition <previous-revision-arn>`
  and wait for stability. Always record the previous revision (printed by the
  deploy script and visible in the workflow log).
- Migrations are written to be backward compatible (additive, expand/contract) so
  rolling the image back remains safe; destructive schema changes get a second
  release after the old version is retired.

---

## 9. AWS infrastructure (Terraform)

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars   # adjust api_domain / certificate_arn / alert_email
terraform init
terraform fmt -check -recursive
terraform validate
terraform plan
terraform apply
```

The configuration has been formatted and validated with Terraform 1.17.3
(`terraform validate` succeeds). A live deployment is optional and requires AWS
credentials and an S3 backend for shared state; this repository does not include
one.

**Bootstrap order**

1. `terraform apply` creates the VPC, ALB/WAF, ECR, Redis, RDS, ECS services,
   IAM and logging.
2. Push to `main`: CI tests, builds, scans, and pushes the first `sha-<commit>`
   image to ECR.
3. Set the GitHub secret/variables listed above (outputs from step 1).
4. Run the deploy workflow (or push again with `ENABLE_DEPLOY=true`), approve in
   the `production` environment, and verify as described above.

### AWS services chosen and why

| Service | Why it was chosen |
|---|---|
| **VPC (2 AZs, public/private subnets, 2 NAT gateways)** | Keeps app, Redis and Postgres off the internet while surviving an AZ failure. |
| **Application Load Balancer** | Managed TLS termination, health checks, cross-zone balancing, access logs to S3. |
| **AWS WAF** | Per-IP rate limiting and managed rule groups at the edge before requests reach Django; logs to CloudWatch. |
| **ECS Fargate (API + worker)** | Separate services of the same image with independent scaling and no server/patch management; Multi-AZ tasks and circuit-breaker rollback. |
| **ECR** | Private registry with immutable tags and scan-on-push, so a rollback target cannot be overwritten. |
| **ElastiCache Redis (replication group, Multi-AZ)** | Celery broker + shared throttle cache; automatic failover, TLS, at-rest encryption, auth token, private subnets. |
| **RDS Postgres (Multi-AZ)** | Durable source of truth with automated backups, PITR and encryption at rest. |
| **Secrets Manager** | Runtime secret injection without baking credentials into images or task definitions. |
| **CloudWatch Logs + metric filters + alarms + SNS** | Collect structured logs, parse JSON events into metrics, alarm on errors, cross-user access attempts and unhealthy targets. |
| **S3 + CloudTrail** | Durable ALB access logs and validated, encrypted, versioned audit logs; VPC Flow Logs cover network-level audit. |
| **IAM + GitHub OIDC** | Short-lived, tightly scoped CI credentials; separate execution and task roles; no static AWS keys. |

**Hardening notes / next steps:** HTTPS is enabled by supplying an ACM
`certificate_arn` (the demo defaults to HTTP-only if empty; HTTP then redirects
to 443 only when a certificate is present). For stricter egress, replace the
0.0.0.0/0 HTTPS rule on the tasks security group with VPC endpoints for ECR,
Secrets Manager, CloudWatch Logs and S3. Add autoscaling on ECS services and a
KMS CMK for Secrets Manager/CloudWatch/Redis if your policy requires customer
managed keys.

---

## 10. Security incident response: elevated errors after a release

1. **Assess quickly.** Check CloudWatch alarms and logs (5xx/`AppErrors`,
   `task.enqueue_failed`, ALB unhealthy targets, ECS deployment events) and
   correlate the error spike with the release timestamp and the new task
   definition revision. In parallel, review GuardDuty and CloudTrail for
   unexpected calls by the deployment credential or role.
2. **Contain the credential and the pipeline.** If credential misuse is suspected,
   immediately disable the credential/revoke sessions, suspend the deploy workflow
   and remove trust, and rotate any secrets it could reach. If only the new
   release is failing, stop the rollout (ECS circuit breaker handles this when
   tasks fail health checks) and do not promote further changes.
3. **Preserve evidence before cleaning up.** Export CloudWatch API/worker logs,
   CloudTrail events, WAF logs, ALB access logs and VPC flow logs to a restricted
   forensic S3 location, note timestamps and the IAM identity/source IP involved,
   and avoid deleting the affected tasks, roles or buckets. Rotate credentials
   rather than deleting them, and record an incident timeline.
4. **Decide pause vs rollback.** Pause deployments when there is any sign of
   pipeline or credential compromise (indicating unauthorised code changes or
   tampering); roll back to the previous known-good image tag when the failure
   correlates with the new release and credentials are not implicated. If both
   are possible, pause first, contain the credential, then roll back through the
   approved rollback workflow using a clean credential.
5. **Recover and verify.** Confirm no further anomalous CloudTrail activity, alarms
   have returned to OK, health checks are 200, a synthetic submit → status cycle
   returns `SUCCESS`, error rates are back to baseline, cross-user access returns
   404, the running task definitions reference the intended image tag, and old
   rotated secrets no longer work.
6. **Communicate.** Post an initial summary to the team channel with impact,
   current status, containment actions and next update time; notify the security
   owner/on-call and management for potential data or credential exposure; keep a
   single incident owner. Close with a blame-free post-incident review containing
   timeline, root cause, what limited blast radius, and follow-up actions with
   owners (credential rotation, IAM tightening, new alarms/tests).

---

## 11. AI use note

As required by the assessment: I used an AI coding assistant (**DeepSeek V4.1
Flash**, via the Pi coding agent with AWS/DevOps reference skills) for reference
and syntax help, boilerplate scaffolding (Django/DRF settings, Dockerfile,
GitHub Actions YAML, Terraform resource syntax), and debugging assistance (for
example, identifying the missing `packaging` dependency and moving DRF throttle
state from per-process memory to Redis so limits are shared across workers).

How I verified the suggestions adopted: I ran the automated test suite
(12 tests passing), built and ran the full Compose stack and exercised the
endpoints with curl (invalid input, success, cross-user 404, rate limit 429,
Redis not published), checked that API and worker logs are structured JSON,
ran `bash -n` on the deploy scripts, and ran `terraform fmt -check -recursive`
and `terraform validate` on the infrastructure. I reviewed the architecture,
security decisions and explanations and can explain them in the walkthrough.
