resource "aws_dynamodb_table" "pipeline_lock" {
  name         = "${local.name}-pipeline-lock"
  billing_mode = "PAY_PER_REQUEST"

  hash_key = "lock_id"

  attribute {
    name = "lock_id"
    type = "S"
  }

  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }

  server_side_encryption {
    enabled = true
  }

  tags = {
    Name    = "ABC Motors Pipeline Lock"
    Purpose = "Prevent concurrent ETL execution"
  }
}
