output "role_arn" {
  description = "ARN of the IRSA IAM role for Kubernetes ServiceAccount annotation (eks.amazonaws.com/role-arn)."
  value       = aws_iam_role.this.arn
}

output "role_name" {
  description = "Name of the IRSA IAM role."
  value       = aws_iam_role.this.name
}

output "policy_arn" {
  description = "ARN of the least-privilege secret-read IAM policy attached to this role."
  value       = aws_iam_policy.rds_secret_access.arn
}
