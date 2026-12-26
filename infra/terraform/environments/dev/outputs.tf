output "vpc_id" {
  description = "Dev VPC ID."
  value       = module.vpc.vpc_id
}

output "eks_cluster_name" {
  description = "Dev EKS cluster name."
  value       = module.eks.cluster_name
}

output "eks_cluster_endpoint" {
  description = "Dev EKS API endpoint."
  value       = module.eks.cluster_endpoint
}

output "eks_oidc_provider_arn" {
  description = "Dev EKS OIDC provider ARN for IRSA."
  value       = module.eks.oidc_provider_arn
}

output "rds_endpoint" {
  description = "Dev RDS PostgreSQL 17 endpoint."
  value       = module.rds_pgvector.db_endpoint
}

output "rds_master_user_secret_arn" {
  description = "Secrets Manager ARN holding the RDS master credentials."
  value       = module.rds_pgvector.db_master_user_secret_arn
}

output "api_irsa_role_arn" {
  description = "IRSA role ARN to annotate on kestrel/kestrel-api ServiceAccount."
  value       = module.iam_irsa_api.role_arn
}

output "mcp_irsa_role_arn" {
  description = "IRSA role ARN to annotate on kestrel/kestrel-mcp ServiceAccount."
  value       = module.iam_irsa_mcp.role_arn
}
