#!/usr/bin/env bash
# Test S3 persistence through one EC2 replacement. Requires a deployed lab.
set -euo pipefail
umask 077
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export AWS_PROFILE="${AWS_PROFILE:-default}"
region="${TF_VAR_region:-ap-southeast-1}"
endpoint="$(terraform -chdir=terraform output -raw endpoint)"
bucket="$(terraform -chdir=terraform output -raw bucket_name)"
mkdir -p results
run_dir="$(mktemp -d "results/s3-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")"
key="$(basename "$run_dir").txt"

echo "Evidence directory: $run_dir"
curl -fsS --max-time 10 "$endpoint/health" | tee "$run_dir/health-before.json"
printf '\nS3 persistence test: %s\n' "$key" > "$run_dir/original.txt"
curl -fsS --max-time 15 -X PUT --data-binary "@$run_dir/original.txt" \
  "$endpoint/blobs/$key" | tee "$run_dir/upload.json"
printf '\n'
aws s3api get-object --region "$region" --bucket "$bucket" --key "$key" \
  "$run_dir/before.txt" > "$run_dir/s3-before.json"
cmp "$run_dir/original.txt" "$run_dir/before.txt"

python3 scripts/benchmark.py --scenario terminate --endpoint "$endpoint" \
  --region "$region" --runs 1 --records 1 --cooldown 0 \
  --out "$run_dir/recovery.csv"

curl -fsS --max-time 10 "$endpoint/health" | tee "$run_dir/health-after.json"
printf '\n'
python3 - "$run_dir" <<'PY'
import csv, json, sys
from pathlib import Path
p = Path(sys.argv[1])
before = json.loads((p / 'health-before.json').read_text())
after = json.loads((p / 'health-after.json').read_text())
with (p / 'recovery.csv').open() as f:
    row = next(csv.DictReader(f))
if not row['new_instance'] or before['instance_id'] == after['instance_id'] or row['new_instance'] != after['instance_id']:
    raise SystemExit('EC2 replacement was not verified; S3 persistence test is inconclusive.')
print('Verified EC2 replacement.')
PY
curl -fsS --max-time 10 "$endpoint/blobs/$key" | tee "$run_dir/app-read-after.json"
printf '\n'
aws s3api get-object --region "$region" --bucket "$bucket" --key "$key" \
  "$run_dir/after.txt" > "$run_dir/s3-after.json"
cmp "$run_dir/original.txt" "$run_dir/after.txt"
shasum -a 256 "$run_dir/original.txt" "$run_dir/before.txt" "$run_dir/after.txt" | tee "$run_dir/checksums.txt"
echo "PASS: object content preserved after EC2 replacement. Evidence: $run_dir"
