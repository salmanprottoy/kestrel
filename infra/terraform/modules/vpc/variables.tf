variable "name_prefix" {
  description = "Prefix applied to VPC resource names."
  type        = string
}

variable "cluster_name" {
  description = "EKS cluster name used for Kubernetes subnet discovery tags."
  type        = string
}

variable "vpc_cidr" {
  description = "IPv4 CIDR block for the VPC."
  type        = string

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0))
    error_message = "vpc_cidr must be a valid IPv4 CIDR block."
  }
}

variable "azs" {
  description = "List of Availability Zones to deploy subnets across (minimum 2)."
  type        = list(string)

  validation {
    condition     = length(var.azs) >= 2
    error_message = "Provide at least 2 Availability Zones for RDS subnet group and EKS high availability."
  }
}

variable "public_subnet_cidrs" {
  description = "CIDR blocks for public subnets (ALB and NAT Gateways only)."
  type        = list(string)

  validation {
    condition     = length(var.public_subnet_cidrs) >= 2
    error_message = "Provide at least 2 public subnet CIDRs."
  }
}

variable "private_app_subnet_cidrs" {
  description = "CIDR blocks for private application subnets (EKS worker nodes)."
  type        = list(string)

  validation {
    condition     = length(var.private_app_subnet_cidrs) >= 2
    error_message = "Provide at least 2 private app subnet CIDRs."
  }
}

variable "private_db_subnet_cidrs" {
  description = "CIDR blocks for isolated private database subnets (RDS PostgreSQL)."
  type        = list(string)

  validation {
    condition     = length(var.private_db_subnet_cidrs) >= 2
    error_message = "Provide at least 2 private DB subnet CIDRs."
  }
}

variable "enable_nat_gateway" {
  description = "Provision NAT Gateway(s) so private app subnets can reach outbound endpoints."
  type        = bool
  default     = true
}

variable "single_nat_gateway" {
  description = "Use a single shared NAT Gateway (dev cost saving) instead of one per AZ (prod HA)."
  type        = bool
  default     = false
}

variable "enable_flow_logs" {
  description = "Enable VPC Flow Logs shipped to CloudWatch Logs."
  type        = bool
  default     = true
}

variable "flow_logs_retention_days" {
  description = "CloudWatch Logs retention period (days) for VPC Flow Logs."
  type        = number
  default     = 30
}

variable "tags" {
  description = "Common tags applied to all resources."
  type        = map(string)
  default     = {}
}
