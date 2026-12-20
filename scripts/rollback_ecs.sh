#!/usr/bin/env bash
# Roll back both ECS services to a previously deployed image tag.
#
# Usage: IMAGE_TAG=sha-<previous-commit> ./scripts/rollback_ecs.sh
for var in IMAGE_TAG IMAGE_NAME ECS_CLUSTER ECS_API_SERVICE ECS_WORKER_SERVICE SUBNETS SECURITY_GROUPS; do
  if [ -z "${!var:-}" ]; then
    echo "Missing required environment variable: ${var}" >&2
    exit 1
  fi
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${SCRIPT_DIR}/deploy_ecs.sh"
