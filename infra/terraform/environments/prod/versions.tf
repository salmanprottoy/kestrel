terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.0"
    }
    tls = {
      source  = "hashicorp/tls"
      version = ">= 4.0"
    }
  }

  # Uncomment and configure for remote encrypted state with DynamoDB locking:
  # backend "s3" {
  #   bucket         = "kestrel-terraform-state-prod"
  #   key            = "prod/terraform.tfstate"
  #   region         = "us-east-1"
  #   encrypt        = true
  #   dynamodb_table = "kestrel-terraform-locks-prod"
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "kestrel"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}
