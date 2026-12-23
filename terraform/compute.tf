data "aws_ssm_parameter" "al2023_arm64" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64"
}

resource "aws_eip" "this" {
  domain = "vpc"
  tags   = { Name = "${local.name}-eip" }
}

resource "aws_launch_template" "app" {
  name_prefix   = "${local.name}-"
  image_id      = data.aws_ssm_parameter.al2023_arm64.value
  instance_type = var.instance_type

  iam_instance_profile {
    name = aws_iam_instance_profile.instance.name
  }

  # IMDSv2 only. Hop limit 2 so the container can reach IMDS for its credentials.
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }

  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      volume_size           = var.root_volume_gb
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  network_interfaces {
    associate_public_ip_address = true
    security_groups             = [aws_security_group.app.id]
    delete_on_termination       = true
  }

  user_data = base64encode(templatefile("${path.module}/user_data.sh.tftpl", {
    region                     = var.region
    eip_allocation_id          = aws_eip.this.id
    asg_name                   = local.asg_name
    table_name                 = aws_dynamodb_table.items.name
    bucket_name                = aws_s3_bucket.data.bucket
    log_group                  = aws_cloudwatch_log_group.app.name
    chaos_token                = var.chaos_token
    watchdog_interval          = var.watchdog_interval_seconds
    watchdog_failure_threshold = var.watchdog_failure_threshold
    app_main_b64               = filebase64("${path.module}/../app/main.py")
    app_requirements_b64       = filebase64("${path.module}/../app/requirements.txt")
    app_dockerfile_b64         = filebase64("${path.module}/../app/Dockerfile")
  }))

  tag_specifications {
    resource_type = "instance"
    tags = {
      Name    = "${local.name}-app"
      Project = var.project
    }
  }

  tag_specifications {
    resource_type = "volume"
    tags = {
      Name    = "${local.name}-app"
      Project = var.project
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_autoscaling_group" "app" {
  name                      = local.asg_name
  min_size                  = 1
  max_size                  = 1
  desired_capacity          = 1
  vpc_zone_identifier       = aws_subnet.public[*].id
  health_check_type         = "EC2" # no ELB; app health is reported by the on-instance watchdog
  health_check_grace_period = 300   # covers docker build + boot; the watchdog starts only after the app is up

  launch_template {
    id      = aws_launch_template.app.id
    version = aws_launch_template.app.latest_version
  }

  # Everything the instance needs at boot must exist before the first instance launches.
  depends_on = [
    aws_iam_role_policy.app,
    aws_iam_role_policy_attachment.ssm,
    aws_cloudwatch_log_group.app,
    aws_route_table_association.public,
    aws_route.internet,
  ]

  tag {
    key                 = "Name"
    value               = "${local.name}-app"
    propagate_at_launch = true
  }

  tag {
    key                 = "Project"
    value               = var.project
    propagate_at_launch = true
  }
}
