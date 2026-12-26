locals {
  name_prefix  = "kestrel-${var.environment}"
  cluster_name = "${local.name_prefix}-eks"

  common_tags = {
    Project     = "kestrel"
    Environment = var.environment
  }
}

module "vpc" {
  source = "../../modules/vpc"

  name_prefix              = local.name_prefix
  cluster_name             = local.cluster_name
  vpc_cidr                 = var.vpc_cidr
  azs                      = var.azs
  public_subnet_cidrs      = var.public_subnet_cidrs
  private_app_subnet_cidrs = var.private_app_subnet_cidrs
  private_db_subnet_cidrs  = var.private_db_subnet_cidrs

  enable_nat_gateway       = true
  single_nat_gateway       = false
  enable_flow_logs         = true
  flow_logs_retention_days = 90

  tags = local.common_tags
}

module "eks" {
  source = "../../modules/eks"

  cluster_name             = local.cluster_name
  cluster_version          = var.cluster_version
  vpc_id                   = module.vpc.vpc_id
  private_subnet_ids       = module.vpc.private_app_subnet_ids
  endpoint_private_access  = true
  endpoint_public_access   = var.cluster_endpoint_public_access
  public_access_cidrs      = var.cluster_endpoint_public_access_cidrs
  log_retention_days       = 90
  node_instance_types      = var.node_instance_types
  node_disk_size_gb        = 100
  node_desired_size        = 3
  node_min_size            = 3
  node_max_size            = 10
  kms_deletion_window_days = 30

  tags = local.common_tags
}

module "rds_pgvector" {
  source = "../../modules/rds_pgvector"

  identifier                 = "${local.name_prefix}-pg17"
  vpc_id                     = module.vpc.vpc_id
  db_subnet_group_name       = module.vpc.db_subnet_group_name
  allowed_security_group_ids = [module.eks.node_security_group_id]

  db_name                               = "kestrel"
  engine_version                        = "17"
  instance_class                        = var.rds_instance_class
  allocated_storage_gb                  = 100
  max_allocated_storage_gb              = 500
  multi_az                              = true
  backup_retention_period               = 30
  deletion_protection                   = true
  skip_final_snapshot                   = false
  kms_deletion_window_days              = 30
  performance_insights_retention_period = 731

  tags = local.common_tags
}

module "iam_irsa_api" {
  source = "../../modules/iam_irsa"

  role_name            = "${local.name_prefix}-api-irsa"
  aws_region           = var.aws_region
  oidc_provider_arn    = module.eks.oidc_provider_arn
  oidc_issuer_url      = module.eks.oidc_issuer_url
  namespace            = var.k8s_namespace
  service_account_name = "kestrel-api"
  rds_secret_arn       = module.rds_pgvector.db_master_user_secret_arn
  kms_key_arn          = module.rds_pgvector.db_kms_key_arn

  tags = local.common_tags
}

module "iam_irsa_mcp" {
  source = "../../modules/iam_irsa"

  role_name            = "${local.name_prefix}-mcp-irsa"
  aws_region           = var.aws_region
  oidc_provider_arn    = module.eks.oidc_provider_arn
  oidc_issuer_url      = module.eks.oidc_issuer_url
  namespace            = var.k8s_namespace
  service_account_name = "kestrel-mcp"
  rds_secret_arn       = module.rds_pgvector.db_master_user_secret_arn
  kms_key_arn          = module.rds_pgvector.db_kms_key_arn

  tags = local.common_tags
}
