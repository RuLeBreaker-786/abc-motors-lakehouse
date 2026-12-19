# ABC Motors, step 17. Uses the Lambda function and DynamoDB table from steps 15 and 16.
resource "aws_iam_role" "sfn" {
  name = "${local.name}-sfn-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "states.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        ArnEquals = {
          "aws:SourceArn" = "arn:aws:states:${var.region}:${split(":", aws_lambda_function.processor.arn)[4]}:stateMachine:${local.name}-daily-load"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "sfn" {
  name = "${local.name}-workflow-policy"
  role = aws_iam_role.sfn.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["lambda:InvokeFunction"]
        Resource = aws_lambda_function.processor.arn
      },
      {
        Effect   = "Allow"
        Action   = ["dynamodb:PutItem", "dynamodb:DeleteItem"]
        Resource = aws_dynamodb_table.pipeline_lock.arn
      }
    ]
  })
}

resource "aws_sfn_state_machine" "daily_load" {
  name       = "${local.name}-daily-load"
  type       = "STANDARD"
  role_arn   = aws_iam_role.sfn.arn
  depends_on = [aws_iam_role_policy.sfn]

  # JSONata expressions run in Step Functions. Both manual and EventBridge
  # inputs pass through unchanged. Expiry is checked independently of TTL cleanup.
  definition = <<-ASL
  {
    "QueryLanguage": "JSONata",
    "StartAt": "AcquireLock",
    "TimeoutSeconds": 900,
    "States": {
      "AcquireLock": {
        "Type": "Task",
        "Resource": "arn:aws:states:::dynamodb:putItem",
        "Arguments": {
          "TableName": "${aws_dynamodb_table.pipeline_lock.name}",
          "Item": {
            "lock_id": {"S": "lake-writer"},
            "owner": {"S": "{% $states.context.Execution.Id %}"},
            "acquired_at": {"S": "{% $now() %}"},
            "expires_at": {"N": "{% $string($floor($toMillis($now()) / 1000) + 360) %}"}
          },
          "ConditionExpression": "attribute_not_exists(lock_id) OR expires_at <= :now",
          "ExpressionAttributeValues": {
            ":now": {"N": "{% $string($floor($toMillis($now()) / 1000)) %}"}
          }
        },
        "Retry": [{
          "ErrorEquals": ["DynamoDB.ConditionalCheckFailedException"],
          "IntervalSeconds": 15, "MaxAttempts": 26, "BackoffRate": 1
        }],
        "Output": "{% $states.input %}",
        "Next": "RunProcessor"
      },
      "RunProcessor": {
        "Type": "Task",
        "Resource": "arn:aws:states:::lambda:invoke",
        "Arguments": {
          "FunctionName": "${aws_lambda_function.processor.arn}",
          "Payload": "{% $states.input %}"
        },
        "TimeoutSeconds": 150,
        "Retry": [{
          "ErrorEquals": ["Lambda.TooManyRequestsException"],
          "IntervalSeconds": 3, "MaxAttempts": 3, "BackoffRate": 2
        }],
        "Output": {"ok": true, "payload": "{% $states.result.Payload %}"},
        "Catch": [{
          "ErrorEquals": ["States.ALL"],
          "Output": {"ok": false, "failure": "{% $states.errorOutput %}"},
          "Next": "ReleaseLock"
        }],
        "Next": "ReleaseLock"
      },
      "ReleaseLock": {
        "Type": "Task",
        "Resource": "arn:aws:states:::dynamodb:deleteItem",
        "Arguments": {
          "TableName": "${aws_dynamodb_table.pipeline_lock.name}",
          "Key": {"lock_id": {"S": "lake-writer"}},
          "ConditionExpression": "attribute_not_exists(lock_id) OR #owner = :me",
          "ExpressionAttributeNames": {"#owner": "owner"},
          "ExpressionAttributeValues": {":me": {"S": "{% $states.context.Execution.Id %}"}}
        },
        "Retry": [{
          "ErrorEquals": ["States.TaskFailed"],
          "IntervalSeconds": 2, "MaxAttempts": 3, "BackoffRate": 2
        }],
        "Output": "{% $states.input %}",
        "Next": "CheckResult"
      },
      "CheckResult": {
        "Type": "Choice",
        "Choices": [{
          "Condition": "{% $states.input.ok and ($states.input.payload.status in ['COMMITTED','REPLAY']) %}",
          "Next": "Completed"
        }],
        "Default": "Failed"
      },
      "Completed": {"Type": "Succeed", "Output": "{% $states.input.payload %}"},
      "Failed": {"Type": "Fail", "Error": "ProcessorFailed", "Cause": "{% $string($states.input) %}"}
    }
  }
  ASL
}

output "state_machine_arn" {
  value = aws_sfn_state_machine.daily_load.arn
}
