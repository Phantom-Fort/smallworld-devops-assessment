#!/usr/bin/env bash
# Deploy an immutable image tag to the api and worker ECS services.
#
# Order of operations:
#   1. Register new task definition revisions pointing at the new image.
#   2. Run database migrations once as a one-off task using the NEW api image.
#   3. Roll the api and worker services and wait for stability.
# Failed deployments are automatically rolled back by the ECS deployment
# circuit breaker; the previous task definition revision is also printed for
# manual rollback using scripts/rollback_ecs.sh.
set -euo pipefail
shopt -s inherit_errexit # make set -e apply inside $(...) too

: "${IMAGE_TAG:?IMAGE_TAG is required (e.g. sha-<commit>)}"
: "${IMAGE_NAME:?IMAGE_NAME is required (e.g. <account>.dkr.ecr.<region>.amazonaws.com/<repo>)}"
: "${ECS_CLUSTER:?ECS_CLUSTER is required}"
: "${ECS_API_SERVICE:?ECS_API_SERVICE is required}"
: "${ECS_WORKER_SERVICE:?ECS_WORKER_SERVICE is required}"
: "${SUBNETS:?SUBNETS is required (comma-separated private subnet IDs)}"
: "${SECURITY_GROUPS:?SECURITY_GROUPS is required (comma-separated security group IDs)}"

IMAGE_URI="${IMAGE_NAME}:${IMAGE_TAG}"

register_revision() {
  local container_name="$1" service_name="$2"
  local current_td task_def_json new_td_arn
  current_td="$(aws ecs describe-services \
    --cluster "$ECS_CLUSTER" --services "$service_name" \
    --query 'services[0].taskDefinition' --output text)"

  task_def_json="$(aws ecs describe-task-definition \
    --task-definition "$current_td" --query 'taskDefinition' --output json \
    | jq --arg IMAGE "$IMAGE_URI" --arg NAME "$container_name" '
        del(.taskDefinitionArn, .revision, .status, .requiresAttributes,
            .compatibilities, .registeredAt, .registeredBy)
        | .containerDefinitions = (.containerDefinitions
            | map(if .name == $NAME then .image = $IMAGE else . end))')"

  new_td_arn="$(aws ecs register-task-definition \
    --cli-input-json "$task_def_json" \
    --query 'taskDefinition.taskDefinitionArn' --output text)"

  # stdout is the return value, so messages go to stderr.
  echo "Previous task definition (${service_name}): ${current_td}" >&2
  echo "New task definition (${service_name}):      ${new_td_arn}" >&2
  echo "${new_td_arn}"
}

# A service also becomes "stable" after the circuit breaker rolls it back, so
# check that it settled on the revision being deployed.
wait_for_service() {
  local service_name="$1" expected_td="$2" running_td
  aws ecs wait services-stable --cluster "$ECS_CLUSTER" --services "$service_name"
  running_td="$(aws ecs describe-services \
    --cluster "$ECS_CLUSTER" --services "$service_name" \
    --query 'services[0].taskDefinition' --output text)"
  if [ "$running_td" != "$expected_td" ]; then
    echo "${service_name} was rolled back: running ${running_td}, expected ${expected_td}." >&2
    return 1
  fi
}

# 1. Register new revisions first (does not shift traffic yet).
API_TD="$(register_revision api "$ECS_API_SERVICE")"
WORKER_TD="$(register_revision worker "$ECS_WORKER_SERVICE")"

# 2. Run migrations once with the new api task definition before rolling.
echo "Running database migrations with the new api image..."
MIGRATE_TASK_ARN="$(aws ecs run-task \
  --cluster "$ECS_CLUSTER" \
  --launch-type FARGATE \
  --task-definition "$API_TD" \
  --started-by "deploy-${IMAGE_TAG}" \
  --network-configuration "awsvpcConfiguration={subnets=[${SUBNETS}],securityGroups=[${SECURITY_GROUPS}],assignPublicIp=DISABLED}" \
  --overrides '{"containerOverrides":[{"name":"api","command":["python","manage.py","migrate","--noinput"]}]}' \
  --query 'tasks[0].taskArn' --output text)"

if [ -z "$MIGRATE_TASK_ARN" ] || [ "$MIGRATE_TASK_ARN" = "None" ]; then
  echo "ECS did not start the migration task. Not rolling services." >&2
  exit 1
fi

echo "Waiting for migration task ${MIGRATE_TASK_ARN}..."
aws ecs wait tasks-stopped --cluster "$ECS_CLUSTER" --tasks "$MIGRATE_TASK_ARN"
EXIT_CODES="$(aws ecs describe-tasks \
  --cluster "$ECS_CLUSTER" --tasks "$MIGRATE_TASK_ARN" \
  --query 'tasks[0].containers[0].exitCode' --output text)"
if [ "$EXIT_CODES" != "0" ]; then
  echo "Migration task failed with exit code ${EXIT_CODES}. Not rolling services." >&2
  exit 1
fi

# 3. Roll both services and wait for stability.
aws ecs update-service --cluster "$ECS_CLUSTER" --service "$ECS_API_SERVICE" \
  --task-definition "$API_TD" > /dev/null
aws ecs update-service --cluster "$ECS_CLUSTER" --service "$ECS_WORKER_SERVICE" \
  --task-definition "$WORKER_TD" > /dev/null

wait_for_service "$ECS_API_SERVICE" "$API_TD"
wait_for_service "$ECS_WORKER_SERVICE" "$WORKER_TD"

echo "Deployment of ${IMAGE_URI} completed successfully."
