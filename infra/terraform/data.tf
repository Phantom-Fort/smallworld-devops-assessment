# ---------------------------------------------------------------------------
# Generated credentials. They are stored in Secrets Manager and injected into
# containers at runtime by ECS; they are never written into task definitions,
# the Docker image or the repository. Terraform state contains them, which is
# why remote state should be encrypted and access-controlled.
# ---------------------------------------------------------------------------
resource "random_password" "db" {
  length  = 24
  special = false
}

resource "random_password" "redis" {
  length  = 32
  special = false
}

resource "random_password" "django_secret" {
  length  = 50
  special = false
}

resource "aws_secretsmanager_secret" "app" {
  name                    = "${var.project}/${var.environment}/app"
  description             = "Application secrets for the SmallWorld processing API"
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret_version" "app" {
  secret_id = aws_secretsmanager_secret.app.id
  secret_string = jsonencode({
    DJANGO_SECRET_KEY = random_password.django_secret.result
    POSTGRES_PASSWORD = random_password.db.result
    REDIS_PASSWORD    = random_password.redis.result
  })
}

# ---------------------------------------------------------------------------
# ElastiCache Redis: private subnets only, Multi-AZ with automatic failover,
# encryption in transit + at rest, auth token required, AOF persistence.
# ---------------------------------------------------------------------------
resource "aws_elasticache_subnet_group" "redis" {
  name       = "${var.project}-${var.environment}-redis-subnets"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_elasticache_replication_group" "redis" {
  replication_group_id = "${var.project}-${var.environment}-redis"
  description          = "Celery broker and shared cache for ${var.project}-${var.environment}"

  engine         = "redis"
  engine_version = "7.1"
  node_type      = "cache.t4g.micro"
  port           = 6379

  num_cache_clusters         = 2
  automatic_failover_enabled = true
  multi_az_enabled           = true
  parameter_group_name       = "default.redis7"

  subnet_group_name  = aws_elasticache_subnet_group.redis.name
  security_group_ids = [aws_security_group.redis.id]

  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  auth_token                 = random_password.redis.result

  snapshot_retention_limit = 5
  snapshot_window          = "03:00-04:00"
  maintenance_window       = "sun:05:00-sun:06:00"

  apply_immediately = false
}

# ---------------------------------------------------------------------------
# RDS Postgres: private, Multi-AZ, encrypted, automated backups + PITR.
# ---------------------------------------------------------------------------
resource "aws_db_subnet_group" "db" {
  name       = "${var.project}-${var.environment}-db-subnets"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_instance" "postgres" {
  identifier = "${var.project}-${var.environment}-db"

  engine         = "postgres"
  engine_version = "16"
  instance_class = "db.t4g.micro"

  allocated_storage     = 20
  max_allocated_storage = 100
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name  = "smallworld"
  username = "smallworld"
  password = random_password.db.result
  port     = 5432

  db_subnet_group_name   = aws_db_subnet_group.db.name
  vpc_security_group_ids = [aws_security_group.rds.id]
  publicly_accessible    = false

  multi_az                   = true
  backup_retention_period    = 7
  backup_window              = "02:00-03:00"
  maintenance_window         = "sun:04:00-sun:05:00"
  copy_tags_to_snapshot      = true
  auto_minor_version_upgrade = true

  deletion_protection       = true
  skip_final_snapshot       = false
  final_snapshot_identifier = "${var.project}-${var.environment}-db-final"

  enabled_cloudwatch_logs_exports = ["postgresql", "upgrade"]

  apply_immediately = false
}
