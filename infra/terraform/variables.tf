variable "aws_region" {
  description = "AWS region for all resources."
  type        = string
  default     = "eu-west-1"
}

variable "project" {
  description = "Project name used in resource names and tags."
  type        = string
  default     = "smallworld"
}

variable "environment" {
  description = "Deployment environment."
  type        = string
  default     = "prod"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC. Must be a /16; /24 subnets are carved from it."
  type        = string
  default     = "10.20.0.0/16"

  validation {
    condition     = can(cidrnetmask(var.vpc_cidr)) && endswith(var.vpc_cidr, "/16")
    error_message = "vpc_cidr must be a valid IPv4 /16 block."
  }
}

variable "api_domain" {
  description = "Public hostname for the API (e.g. api.example.com). Leave empty to accept only the ALB DNS name."
  type        = string
  default     = ""
}

variable "certificate_arn" {
  description = "ACM certificate ARN for HTTPS on the ALB. When empty, the ALB listens on HTTP only (demo)."
  type        = string
  default     = ""
}

variable "image_tag" {
  description = "Image tag used when the ECS services are first created. CI deployments update task definitions to sha-<commit> tags afterwards."
  type        = string
  default     = "bootstrap"
}

variable "api_desired_count" {
  description = "Number of API tasks spread across availability zones."
  type        = number
  default     = 2

  validation {
    condition     = var.api_desired_count >= 2
    error_message = "Keep at least 2 API tasks for availability."
  }
}

variable "worker_desired_count" {
  description = "Number of Celery worker tasks spread across availability zones."
  type        = number
  default     = 2

  validation {
    condition     = var.worker_desired_count >= 2
    error_message = "Keep at least 2 worker tasks for availability."
  }
}

variable "alert_email" {
  description = "Optional email address subscribed to the operations alarm topic."
  type        = string
  default     = ""
}

variable "github_repo" {
  description = "GitHub repository (owner/name) allowed to assume the CI deploy role via OIDC."
  type        = string
  default     = "Phantom-Fort/smallworld-devops-assessment"
}
