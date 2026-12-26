locals {
  oidc_provider_host = trimprefix(var.oidc_issuer_url, "https://")
}

data "aws_iam_policy_document" "assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [var.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_provider_host}:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "${local.oidc_provider_host}:sub"
      values   = ["system:serviceaccount:${var.namespace}:${var.service_account_name}"]
    }
  }
}

resource "aws_iam_role" "this" {
  name               = var.role_name
  description        = "IRSA role scoped strictly to system:serviceaccount:${var.namespace}:${var.service_account_name}."
  assume_role_policy = data.aws_iam_policy_document.assume_role.json

  tags = var.tags
}

data "aws_iam_policy_document" "rds_secret_access" {
  statement {
    sid    = "ReadRdsMasterSecret"
    effect = "Allow"
    actions = [
      "secretsmanager:GetSecretValue",
      "secretsmanager:DescribeSecret",
    ]
    resources = [var.rds_secret_arn]
  }

  statement {
    sid    = "DecryptRdsSecretKeyViaSecretsManager"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:DescribeKey",
    ]
    resources = [var.kms_key_arn]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["secretsmanager.${var.aws_region}.amazonaws.com"]
    }
  }
}

resource "aws_iam_policy" "rds_secret_access" {
  name        = "${var.role_name}-rds-secret-read"
  description = "Least-privilege read access to the Kestrel RDS Secrets Manager secret and KMS key."
  policy      = data.aws_iam_policy_document.rds_secret_access.json

  tags = var.tags
}

resource "aws_iam_role_policy_attachment" "rds_secret_access" {
  role       = aws_iam_role.this.name
  policy_arn = aws_iam_policy.rds_secret_access.arn
}
