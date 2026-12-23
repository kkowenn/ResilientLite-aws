output "endpoint" {
  value = "http://${aws_eip.this.public_ip}"
}

output "asg_name" {
  value = aws_autoscaling_group.app.name
}

output "table_name" {
  value = aws_dynamodb_table.items.name
}

output "bucket_name" {
  value = aws_s3_bucket.data.bucket
}

output "log_group" {
  value = aws_cloudwatch_log_group.app.name
}
