# ResilientLite

ResilientLite is an AWS infrastructure project built with Terraform to explore lower hosting costs with automatic recovery.

AWS proof of concept conducted on December 22–23, 2026 in Singapore (`ap-southeast-1`). Automatic recovery, DynamoDB persistence, and S3 object integrity were demonstrated. Cost comparison is pending.

## Architecture

![ResilientLite AWS architecture diagram](diagram.png)

## Components and resources

The table summarizes the Terraform configuration used for the POC.

| Component | Configuration | Purpose | Source |
| --- | --- | --- | --- |
| VPC and subnets | 1 VPC, 2 public subnets across 2 Availability Zones | Network for the application and replacement instances | [network.tf](terraform/network.tf) |
| Internet routing | 1 internet gateway, 1 public route table, and subnet associations | Internet access for the application and boot dependencies | [network.tf](terraform/network.tf) |
| EC2 and Auto Scaling | 1 ASG with desired/min/max capacity of 1; `t4g.micro` | Run one instance at a time and replace unhealthy instances | [compute.tf](terraform/compute.tf), [variables.tf](terraform/variables.tf) |
| Launch template | Amazon Linux 2023 ARM64, encrypted 20 GB gp3 root volume, and user-data | Configure and bootstrap each instance | [compute.tf](terraform/compute.tf), [user_data.sh.tftpl](terraform/user_data.sh.tftpl), [variables.tf](terraform/variables.tf) |
| Elastic IP | 1 address | Keep a consistent public address when a replacement takes over | [compute.tf](terraform/compute.tf), [user_data.sh.tftpl](terraform/user_data.sh.tftpl) |
| Application and watchdog | Docker, FastAPI, and a local health-check service | Serve requests and report application failures to Auto Scaling | [main.py](app/main.py), [Dockerfile](app/Dockerfile), [user_data.sh.tftpl](terraform/user_data.sh.tftpl) |
| DynamoDB | 1 on-demand table with point-in-time recovery enabled | Store application records outside the instance | [storage.tf](terraform/storage.tf), [main.py](app/main.py) |
| S3 | 1 bucket with versioning, encryption, and public access blocked | Store application objects outside the instance | [storage.tf](terraform/storage.tf), [main.py](app/main.py) |
| VPC endpoints | 2 gateway endpoints: S3 and DynamoDB | Route storage traffic through service endpoints | [network.tf](terraform/network.tf) |
| Security groups | Application group with HTTP ingress and outbound access; default group with no rules | Control network access; HTTP defaults to `0.0.0.0/0` unless restricted | [network.tf](terraform/network.tf), [variables.tf](terraform/variables.tf) |
| IAM | Instance role, instance profile, application policy, and SSM policy attachment | Grant permissions for storage, logging, recovery, and instance management | [iam.tf](terraform/iam.tf) |
| CloudWatch Logs | 1 log group with 7-day retention | Collect application container logs | [storage.tf](terraform/storage.tf), [user_data.sh.tftpl](terraform/user_data.sh.tftpl), [variables.tf](terraform/variables.tf) |

## POC results and KPI targets

Two timed instance termination runs, one simulated cross-AZ run, and one initial manual replacement test were completed.

| KPI | Target | POC result |
| --- | --- | --- |
| Automatic instance replacement | Success | Passed |
| Instance recovery | < 3 min | 216.7 s and 221.6 s; both missed target |
| Simulated cross-AZ recovery | < 5 min | 207.2 s; 205.9 s downtime — passed |
| Elastic IP recovery | Same public IP | Passed in all three timed runs |
| DynamoDB persistence | Zero missing records | 41 records present on Dec 22; 1/1 readable in the Dec 23 test |
| S3 persistence | Zero missing or changed objects | Passed: 1 object (53 bytes), identical before/after SHA-256 |
| Manual recovery steps | 0 per run | 0 in all three timed runs |
| Resource cleanup | Zero remaining resources | Passed; Terraform state and AWS resource checks confirmed cleanup |
| Cost reduction | > 50% vs. two instances, an ALB, and one NAT gateway | Pending billing and baseline comparison |

Recovery time means fault injection → public endpoint healthy. The simulated AZ test moved the workload from AZ-A to AZ-B by restricting ASG subnets and terminating the original instance. Container and app-hang recovery remain unmeasured. Report downtime alongside cost savings because the baseline provides different availability.

## POC evidence and test results

The 30-page POC report documents AWS Console screenshots, test steps, recovery results, and cleanup.

**EC2 instance recovery** — the replacement instance is Running with all three status checks passed, while the previous instances are Terminated (POC report, page 20).

![EC2 replacement instance running after termination](docs/evidence/ec2-instance-recovery.png)

**Auto Scaling activity** — successful termination and launch events from the initial POC and both December 22 recovery scenarios, including the initial launch error before AWS account validation (POC report, page 25).

![Auto Scaling activity history showing automatic EC2 replacement](docs/evidence/autoscaling-activity.png)

The full report and remaining test evidence are stored locally in the Git-ignored `results/` directory.

| Evidence | Local path |
| --- | --- |
| POC report and screenshots | `results/ResilientLite_Self-Healing-AWS_POC.pdf` |
| Initial POC summary | `results/poc-summary.md` |
| EC2 recovery benchmark | `results/terminate-20261222-163015.csv` |
| Simulated cross-AZ benchmark | `results/cross-az-20261222-164823.csv` |
| S3 persistence test and SHA-256 checksums | `results/s3-20261223T040629Z-zntcCK/` |
| Preliminary AWS billing export | `results/2026-12-22/billing-by-region-2026-12-23.csv` |

The displayed screenshots are cropped from the original report to omit public IP addresses and unnecessary console areas. The preliminary billing export reports approximately $0.0142 for Singapore on December 22; project-level cost attribution and baseline savings are still pending.

## Repository structure

```text
resilientlite/
├── terraform/           # AWS infrastructure and EC2 bootstrap
├── app/                 # FastAPI application and Dockerfile
├── scripts/
│   ├── plan.sh          # Save Terraform plans
│   ├── benchmark.py     # Recovery and persistence tests
│   ├── test-s3.sh       # S3 object integrity after EC2 replacement
│   └── cost.py          # Cost comparison
├── docs/
│   └── evidence/        # Shareable test evidence
├── plans/               # Local Terraform plans (Git-ignored)
├── results/             # Local test results (Git-ignored)
├── .github/workflows/   # CI validation
├── diagram.png          # Architecture diagram
└── README.md
```

## Scripts

| Script | Purpose |
| --- | --- |
| [`plan.sh`](scripts/plan.sh) | Save timestamped text and executable plans in Git-ignored `plans/`; no deployment |
| [`benchmark.py`](scripts/benchmark.py) | Inject failures, poll recovery, check DynamoDB records, and export CSV; crash/hang tests require a chaos token |
| [`test-s3.sh`](scripts/test-s3.sh) | Upload a test object, trigger EC2 replacement, and verify identical S3 object contents |
| [`cost.py`](scripts/cost.py) | Estimate monthly costs against the baseline; accepts `--prices` |

**Benchmark limitations:** recovery is estimated from external polling and replacement-launch timing; watchdog detection and brief outages require additional instrumentation. Full DynamoDB record-content verification is still needed; S3 integrity was verified for one object.

**Cost estimates are incomplete:** default prices are unverified and exclude traffic, ALB/NAT usage charges, CloudWatch, DynamoDB/PITR, S3, and tax. Validate savings against actual billing.
