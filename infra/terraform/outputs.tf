output "alb_dns_name" {
  description = "Public DNS name of the Application Load Balancer."
  value       = aws_lb.main.dns_name
}

output "ecr_repository_url" {
  description = "Private ECR repository URL that CI pushes immutable sha tags to."
  value       = aws_ecr_repository.app.repository_url
}

output "ecs_cluster_name" {
  value = aws_ecs_cluster.main.name
}

output "ecs_api_service_name" {
  value = aws_ecs_service.api.name
}

output "ecs_worker_service_name" {
  value = aws_ecs_service.worker.name
}

output "private_subnet_ids" {
  description = "Comma-separated private subnet IDs for one-off migration tasks."
  value       = join(",", aws_subnet.private[*].id)
}

output "ecs_tasks_security_group_id" {
  value = aws_security_group.ecs_tasks.id
}

output "github_build_role_arn" {
  description = "Set as repository secret AWS_BUILD_ROLE_ARN for GitHub Actions."
  value       = aws_iam_role.github_build.arn
}

output "github_deploy_role_arn" {
  description = "Set as repository secret AWS_DEPLOY_ROLE_ARN for GitHub Actions."
  value       = aws_iam_role.github_deploy.arn
}

output "alarms_topic_arn" {
  value = aws_sns_topic.alarms.arn
}

output "redis_primary_endpoint" {
  description = "Private primary endpoint of the Redis replication group."
  value       = aws_elasticache_replication_group.redis.primary_endpoint_address
}

output "db_endpoint" {
  description = "Private Postgres endpoint."
  value       = aws_db_instance.postgres.address
}
