# Step 21. prepare creates the schema and snapshot location from the committed Parquet files.
variable "abc_snapshot" {
  type = object({
    run     = string
    columns = map(list(object({ name = string, type = string })))
  })
  validation {
    condition     = can(regex("^DAY3/[0-9a-f]{32}$", var.abc_snapshot.run)) && length(var.abc_snapshot.columns) == 7
    error_message = "Prepare the committed DAY3 snapshot first."
  }
}

resource "aws_glue_catalog_database" "abc" {
  name = "abc_motors_dev_lake"
}

resource "aws_glue_catalog_table" "abc" {
  for_each      = var.abc_snapshot.columns
  name          = each.key
  database_name = aws_glue_catalog_database.abc.name
  table_type    = "EXTERNAL_TABLE"
  parameters    = { EXTERNAL = "TRUE", classification = "parquet" }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.lake.id}/analytics/${var.abc_snapshot.run}/${each.key}/"
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"
    ser_de_info {
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
    }
    dynamic "columns" {
      for_each = each.value
      content {
        name = columns.value.name
        type = columns.value.type
      }
    }
  }
}

resource "aws_athena_workgroup" "abc" {
  name = "${local.name}-analytics"
  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = true
    bytes_scanned_cutoff_per_query     = 1073741824
    result_configuration {
      output_location = "s3://${aws_s3_bucket.athena_results.id}/queries/"
      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}
