#!/usr/bin/env bash
# Save each plan locally; never applies infrastructure changes.
set -euo pipefail
umask 077

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$project_dir/plans"
run_dir="$(mktemp -d "$project_dir/plans/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")"
printf 'Saving plan to %s\n' "$run_dir"

terraform -chdir="$project_dir/terraform" plan -no-color -input=false \
  -out="$run_dir/plan.tfplan" 2>&1 | tee "$run_dir/plan.txt"
