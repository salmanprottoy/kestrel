output "db_instance_id" {
  description = "RDS instance identifier."
  value       = aws_db_instance.this.id
}

output "db_endpoint" {
  description = "RDS connection endpoint (host:port)."
  value       = aws_db_instance.this.endpoint
}

output "db_address" {
  description = "RDS hostname."
  value       = aws_db_instance.this.address
}

output "db_port" {
  description = "RDS TCP port."
  value       = aws_db_instance.this.port
}

output "db_name" {
  description = "Initial PostgreSQL database name."
  value       = aws_db_instance.this.db_name
}

output "db_master_user_secret_arn" {
  description = "ARN of the AWS Secrets Manager secret storing the managed master DB credentials."
  value       = aws_db_instance.this.master_user_secret[0].secret_arn
}

output "db_kms_key_arn" {
  description = "ARN of the KMS key encrypting RDS storage and the master user secret."
  value       = aws_kms_key.rds.arn
}

output "security_group_id" {
  description = "ID of the RDS security group."
  value       = aws_security_group.rds.id
}
