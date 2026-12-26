variable "role_name" {
  description = "Name of the IAM role assumed by the Kubernetes ServiceAccount via IRSA."
  type        = string
}

variable "aws_region" {
  description = "AWS region used to scope kms:ViaService condition to regional Secrets Manager."
  type        = string
}

variable "oidc_provider_arn" {
  description = "ARN of the EKS IAM OIDC identity provider."
  type        = string
}

variable "oidc_issuer_url" {
  description = "OIDC issuer URL of the EKS cluster (with or without https:// prefix)."
  type        = string
}

variable "namespace" {
  description = "Kubernetes namespace owning the ServiceAccount."
  type        = string
  default     = "kestrel"
}

variable "service_account_name" {
  description = "Kubernetes ServiceAccount name allowed to assume this IAM role."
  type        = string
}

variable "rds_secret_arn" {
  description = "Exact AWS Secrets Manager secret ARN for the RDS master credentials (no wildcards)."
  type        = string

  validation {
    condition     = !can(regex("\\*", var.rds_secret_arn)) && can(regex("^arn:aws[a-z-]*:secretsmanager:", var.rds_secret_arn))
    error_message = "rds_secret_arn must be a specific Secrets Manager ARN without wildcards."
  }
}

variable "kms_key_arn" {
  description = "Exact KMS key ARN protecting the RDS secret (no wildcards)."
  type        = string

  validation {
    condition     = !can(regex("\\*", var.kms_key_arn)) && can(regex("^arn:aws[a-z-]*:kms:", var.kms_key_arn))
    error_message = "kms_key_arn must be a specific KMS key ARN without wildcards."
  }
}

variable "tags" {
  description = "Common tags applied to all resources."
  type        = map(string)
  default     = {}
}
