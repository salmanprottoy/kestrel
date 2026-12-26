variable "identifier" {
  description = "RDS DB instance identifier."
  type        = string
}

variable "vpc_id" {
  description = "VPC ID where the RDS security group is created."
  type        = string
}

variable "db_subnet_group_name" {
  description = "Name of the isolated private DB subnet group."
  type        = string
}

variable "allowed_security_group_ids" {
  description = "Security group IDs allowed to reach PostgreSQL on TCP 5432 (strictly EKS worker nodes)."
  type        = list(string)

  validation {
    condition     = length(var.allowed_security_group_ids) >= 1
    error_message = "At least one EKS node security group ID must be provided; 0.0.0.0/0 access is disallowed."
  }
}

variable "db_name" {
  description = "Initial PostgreSQL database name."
  type        = string
  default     = "kestrel"
}

variable "master_username" {
  description = "Master database username (password is managed automatically by AWS Secrets Manager)."
  type        = string
  default     = "kestrel_admin"
}

variable "engine_version" {
  description = "PostgreSQL engine version (17.x supports pgvector halfvec indexes)."
  type        = string
  default     = "17"
}

variable "instance_class" {
  description = "RDS instance class."
  type        = string
  default     = "db.t4g.medium"
}

variable "allocated_storage_gb" {
  description = "Initial allocated storage (GiB)."
  type        = number
  default     = 50
}

variable "max_allocated_storage_gb" {
  description = "Maximum storage autoscaling limit (GiB)."
  type        = number
  default     = 200
}

variable "multi_az" {
  description = "Enable Multi-AZ standby deployment for high availability."
  type        = bool
  default     = true
}

variable "backup_retention_period" {
  description = "Number of days to retain automated backups."
  type        = number
  default     = 7

  validation {
    condition     = var.backup_retention_period >= 1 && var.backup_retention_period <= 35
    error_message = "backup_retention_period must be between 1 and 35 days."
  }
}

variable "deletion_protection" {
  description = "Prevent accidental deletion of the RDS instance."
  type        = bool
  default     = true
}

variable "skip_final_snapshot" {
  description = "Skip final snapshot on destroy (false recommended for production)."
  type        = bool
  default     = false
}

variable "kms_deletion_window_days" {
  description = "Waiting period (days) before deleting the RDS KMS key."
  type        = number
  default     = 30
}

variable "performance_insights_retention_period" {
  description = "Performance Insights retention period in days (7 or 731)."
  type        = number
  default     = 7
}

variable "tags" {
  description = "Common tags applied to all resources."
  type        = map(string)
  default     = {}
}
