variable "region" {
  description = "AWS region."
  type        = string
  default     = "ap-southeast-1"
}

variable "project" {
  description = "Name prefix for all resources."
  type        = string
  default     = "resilientlite"
}

variable "instance_type" {
  description = "Graviton instance type (the AMI is arm64)."
  type        = string
  default     = "t4g.micro"
}

variable "root_volume_gb" {
  type    = number
  default = 20
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "allowed_http_cidrs" {
  description = "CIDRs allowed to reach port 80. Restrict this for anything beyond a lab."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "log_retention_days" {
  type    = number
  default = 7
}

variable "watchdog_interval_seconds" {
  description = "How often the on-instance watchdog probes /health."
  type        = number
  default     = 5
}

variable "watchdog_failure_threshold" {
  description = "Consecutive failed probes before the instance is marked Unhealthy in the ASG."
  type        = number
  default     = 3
}

variable "chaos_token" {
  description = "If non-empty, enables /chaos/* endpoints guarded by this token (for benchmarks only). Leave empty in normal use."
  type        = string
  default     = ""
  sensitive   = true
}
