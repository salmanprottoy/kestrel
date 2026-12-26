variable "aws_region" {
  description = "AWS region for the prod environment."
  type        = string
  default     = "us-east-1"
}

variable "environment" {
  description = "Deployment environment label."
  type        = string
  default     = "prod"
}

variable "vpc_cidr" {
  description = "IPv4 CIDR block for the prod VPC."
  type        = string
  default     = "10.20.0.0/16"
}

variable "azs" {
  description = "Availability Zones for prod subnets (3 AZs recommended)."
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b", "us-east-1c"]
}

variable "public_subnet_cidrs" {
  description = "Public subnet CIDRs (ALB and per-AZ NAT Gateways only)."
  type        = list(string)
  default     = ["10.20.0.0/24", "10.20.1.0/24", "10.20.2.0/24"]
}

variable "private_app_subnet_cidrs" {
  description = "Private application subnet CIDRs (EKS worker nodes)."
  type        = list(string)
  default     = ["10.20.10.0/24", "10.20.11.0/24", "10.20.12.0/24"]
}

variable "private_db_subnet_cidrs" {
  description = "Isolated private DB subnet CIDRs (Multi-AZ RDS PostgreSQL)."
  type        = list(string)
  default     = ["10.20.20.0/24", "10.20.21.0/24", "10.20.22.0/24"]
}

variable "cluster_version" {
  description = "EKS Kubernetes version."
  type        = string
  default     = "1.31"
}

variable "cluster_endpoint_public_access" {
  description = "Keep EKS API server private in production (access via VPN/bastion/Direct Connect)."
  type        = bool
  default     = false
}

variable "cluster_endpoint_public_access_cidrs" {
  description = "Allowed IPv4 CIDRs if cluster_endpoint_public_access is explicitly enabled."
  type        = list(string)
  default     = []
}

variable "node_instance_types" {
  description = "EC2 instance types for prod worker nodes."
  type        = list(string)
  default     = ["m6i.large"]
}

variable "rds_instance_class" {
  description = "RDS instance class for prod PostgreSQL 17."
  type        = string
  default     = "db.r6g.large"
}

variable "k8s_namespace" {
  description = "Kubernetes namespace hosting Kestrel workloads."
  type        = string
  default     = "kestrel"
}
