output "cluster_name" {
  description = "EKS cluster name."
  value       = aws_eks_cluster.this.name
}

output "cluster_endpoint" {
  description = "EKS Kubernetes API server endpoint."
  value       = aws_eks_cluster.this.endpoint
}

output "cluster_certificate_authority_data" {
  description = "Base64-encoded CA certificate required to communicate with the cluster."
  value       = aws_eks_cluster.this.certificate_authority[0].data
}

output "cluster_security_group_id" {
  description = "EKS-managed primary security group ID attached to cluster ENIs and nodes."
  value       = aws_eks_cluster.this.vpc_config[0].cluster_security_group_id
}

output "node_security_group_id" {
  description = "Dedicated security group ID attached to worker nodes via the launch template."
  value       = aws_security_group.nodes.id
}

output "oidc_provider_arn" {
  description = "ARN of the EKS IAM OIDC identity provider for IRSA."
  value       = aws_iam_openid_connect_provider.eks.arn
}

output "oidc_issuer_url" {
  description = "OIDC issuer URL of the EKS cluster."
  value       = aws_eks_cluster.this.identity[0].oidc[0].issuer
}

output "secrets_kms_key_arn" {
  description = "ARN of the KMS key encrypting Kubernetes Secrets."
  value       = aws_kms_key.eks_secrets.arn
}
