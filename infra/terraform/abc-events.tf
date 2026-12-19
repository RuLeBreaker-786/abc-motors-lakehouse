# The processor accepts exactly the three supplied batch paths. Pass through the full S3 event.
resource "aws_cloudwatch_event_rule" "manifest" {
  name        = "${local.name}-manifest-arrived"
  description = "Start the ABC Motors workflow only on batch completion"
  event_pattern = jsonencode({
    source        = ["aws.s3"]
    "detail-type" = ["Object Created"]
    detail = {
      bucket = { name = [aws_s3_bucket.lake.id] }
      object = { key = [for n in [1, 2, 3] : "bronze/DAY${n}/_manifest.json"] }
    }
  })
}

resource "aws_iam_role" "events" {
  name = "${local.name}-events-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.manifest.arn } }
    }]
  })
}

resource "aws_iam_role_policy" "events" {
  name = "${local.name}-start-daily-load"
  role = aws_iam_role.events.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "states:StartExecution"
      Resource = aws_sfn_state_machine.daily_load.arn
    }]
  })
}

resource "aws_sqs_queue" "events_dlq" {
  name                      = "${local.name}-eventbridge-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue_policy" "events_dlq" {
  queue_url = aws_sqs_queue.events_dlq.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.events_dlq.arn
      Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.manifest.arn } }
    }]
  })
}

resource "aws_cloudwatch_event_target" "workflow" {
  rule      = aws_cloudwatch_event_rule.manifest.name
  target_id = "abc-motors-workflow"
  arn       = aws_sfn_state_machine.daily_load.arn
  role_arn  = aws_iam_role.events.arn

  dead_letter_config {
    arn = aws_sqs_queue.events_dlq.arn
  }
  retry_policy {
    maximum_event_age_in_seconds = 3600
    maximum_retry_attempts       = 10
  }
  depends_on = [aws_iam_role_policy.events, aws_sqs_queue_policy.events_dlq]
}

# Only one notification configuration per bucket. Preflight checks for existing destinations.
resource "aws_s3_bucket_notification" "lake_events" {
  bucket      = aws_s3_bucket.lake.id
  eventbridge = true
  depends_on  = [aws_cloudwatch_event_target.workflow]
}

output "events_dlq_url" {
  value = aws_sqs_queue.events_dlq.id
}
