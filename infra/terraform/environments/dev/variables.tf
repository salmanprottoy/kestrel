variable "aws_region" {
  description = "AWS region for the dev environment."
  type        = string
  default     = "us-east-1"
}

variable "environment" {
  description = "Deployment environment label."
  type        = string
  default     = "dev"
}

variable "vpc_cidr" {
  description = "IPv4 CIDR block for the dev VPC."
  type        = string
  default     = "10.10.0.0/16"
}

variable "azs" {
  description = "Availability Zones for dev subnets."
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]
}

variable "public_subnet_cidrs" {
  description = "Public subnet CIDRs (ALB and NAT Gateway only)."
  type        = list(string)
  default     = ["10.10.0.0/24", "10.10.1.0/24"]
}

variable "private_app_subnet_cidrs" {
  description = "Private application subnet CIDRs (EKS worker nodes)."
  type        = list(string)
  default     = ["10.10.10.0/24", "10.10.11.0/24"]
}

variable "private_db_subnet_cidrs" {
  description = "Isolated private DB subnet CIDRs (RDS PostgreSQL)."
  type        = list(string)
  default     = ["10.10.20.0/24", "10.10.21.0/24"]
}

variable "cluster_version" {
  description = "EKS Kubernetes version."
  type        = string
  default     = "1.31"
}

variable "cluster_endpoint_public_access" {
  description = "Expose EKS public endpoint for dev administration (restricted by CIDRs)."
  type        = bool
  default     = true
}

variable "cluster_endpoint_public_access_cidrs" {
  description = "Allowed IPv4 CIDRs for the dev EKS public endpoint."
  type        = list(string)
  default     = ["203.0.113.0/24"]
}

variable "node_instance_types" {
  description = "EC2 instance types for dev worker nodes."
  type        = list(string)
  default     = ["t3.medium"]
}

variable "rds_instance_class" {
  description = "RDS instance class for dev PostgreSQL 17."
  type        = string
  default     = "db.t4g.medium"
}

variable "k8s_namespace" {
  description = "Kubernetes namespace hosting Kestrel workloads."
  type        = string
  default     = "kestrel"
}
