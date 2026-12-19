resource "aws_lambda_layer_version" "arrow" {
  layer_name               = "${local.name}-arrow"
  compatible_runtimes      = ["python3.12"]
  compatible_architectures = ["x86_64"]
  filename                 = "${path.module}/../../abc-cloud/build/arrow.zip"
  source_code_hash         = filebase64sha256("${path.module}/../../abc-cloud/build/arrow.zip")
}

resource "aws_lambda_function" "processor" {
  function_name    = "${local.name}-processor"
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  handler          = "handler.handler"
  filename         = "${path.module}/../../abc-cloud/build/processor.zip"
  source_code_hash = filebase64sha256("${path.module}/../../abc-cloud/build/processor.zip")
  layers           = [aws_lambda_layer_version.arrow.arn]
  memory_size      = 1024
  timeout          = 120

  environment {
    variables = {
      LAKE_BUCKET = aws_s3_bucket.lake.id
    }
  }

  depends_on = [aws_iam_role_policy.lambda, aws_cloudwatch_log_group.pipeline]
}

output "processor_name" {
  value = aws_lambda_function.processor.function_name
}
