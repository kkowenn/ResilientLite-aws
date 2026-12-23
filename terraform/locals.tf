data "aws_caller_identity" "current" {}

locals {
  name     = var.project
  asg_name = "${var.project}-asg"
  account  = data.aws_caller_identity.current.account_id
}
