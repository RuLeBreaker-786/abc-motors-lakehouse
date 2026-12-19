# Console alarms only. No notification subscriptions or automatic remediation.
locals {
  abc_monitors = {
    "lambda-errors" = {
      namespace  = "AWS/Lambda"
      metric     = "Errors"
      dimensions = tomap({ FunctionName = aws_lambda_function.processor.function_name })
      help       = "Inspect the processor log group and audit/failures."
    }
    "lambda-throttles" = {
      namespace  = "AWS/Lambda"
      metric     = "Throttles"
      dimensions = tomap({ FunctionName = aws_lambda_function.processor.function_name })
      help       = "Check Lambda concurrency and workflow retries."
    }
    "workflow-failed" = {
      namespace  = "AWS/States"
      metric     = "ExecutionsFailed"
      dimensions = tomap({ StateMachineArn = aws_sfn_state_machine.daily_load.arn })
      help       = "Inspect the failed state and execution history."
    }
    "workflow-timeout" = {
      namespace  = "AWS/States"
      metric     = "ExecutionsTimedOut"
      dimensions = tomap({ StateMachineArn = aws_sfn_state_machine.daily_load.arn })
      help       = "Inspect workflow duration and lease expiry before attempting a replay."
    }
    "event-delivery" = {
      namespace  = "AWS/Events"
      metric     = "FailedInvocations"
      dimensions = tomap({ RuleName = aws_cloudwatch_event_rule.manifest.name })
      help       = "Inspect EventBridge target permissions and delivery failures."
    }
    "dlq-backlog" = {
      namespace  = "AWS/SQS"
      metric     = "ApproximateNumberOfMessagesVisible"
      dimensions = tomap({ QueueName = aws_sqs_queue.events_dlq.name })
      help       = "Inspect undelivered events in the ABC Motors EventBridge DLQ."
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "abc" {
  for_each            = local.abc_monitors
  alarm_name          = "${local.name}-${each.key}"
  alarm_description   = each.value.help
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  statistic           = each.key == "dlq-backlog" ? "Maximum" : "Sum"
  period              = 300
  evaluation_periods  = 1
  treat_missing_data  = "notBreaching"
}
