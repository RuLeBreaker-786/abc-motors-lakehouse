output "lake_bucket" {
  description = "ABC Motors S3 Data Lake"
  value       = aws_s3_bucket.lake.id
}

output "athena_results_bucket" {
  description = "ABC Motors Athena Results Bucket"
  value       = aws_s3_bucket.athena_results.id
}

output "lake_bucket_arn" {
  description = "Data Lake Bucket ARN"
  value       = aws_s3_bucket.lake.arn
}

output "aws_region" {
  description = "Deployment Region"
  value       = var.region
}

output "lambda_role_arn" {
  description = "ABC Motors Lambda execution role"
  value       = aws_iam_role.lambda.arn
}

output "lambda_log_group" {
  description = "ABC Motors Lambda CloudWatch log group"
  value       = aws_cloudwatch_log_group.pipeline.name
}

output "dynamodb_lock_table" {
  description = "ABC Motors pipeline lock table"
  value       = aws_dynamodb_table.pipeline_lock.name
}

output "dynamodb_lock_table_arn" {
  description = "DynamoDB pipeline lock ARN"
  value       = aws_dynamodb_table.pipeline_lock.arn
}
