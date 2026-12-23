#!/usr/bin/env python3
"""Cost model: ResilientLite vs a defined HA baseline. Prices are USD/hour (or per GB-month).

!! The default prices below are ESTIMATES for ap-southeast-1 and are NOT verified.
!! Check them against the AWS pricing pages (or the Pricing Calculator) before quoting any number.
Override with:  cost.py --prices my_prices.json
"""
import argparse
import json

PRICES = {
    "ec2_t4g_micro_hr": 0.0106,
    "ebs_gp3_gb_month": 0.0952,
    "public_ipv4_hr": 0.005,
    "alb_hr": 0.0252,
    "nat_gw_hr": 0.059,
}
HOURS_PER_MONTH = 730
DISK_GB = 20


def monthly(p):
    ebs = lambda n: n * DISK_GB * p["ebs_gp3_gb_month"]
    lite = (p["ec2_t4g_micro_hr"] + p["public_ipv4_hr"]) * HOURS_PER_MONTH + ebs(1)
    # HA baseline: 2 instances in 2 AZs behind an ALB (2 public IPs), 1 NAT gateway (1 EIP).
    ha = (2 * p["ec2_t4g_micro_hr"] + p["alb_hr"] + 2 * p["public_ipv4_hr"]
          + p["nat_gw_hr"] + p["public_ipv4_hr"]) * HOURS_PER_MONTH + ebs(2)
    return lite, ha


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--prices")
    a = ap.parse_args()
    prices = {**PRICES, **(json.load(open(a.prices)) if a.prices else {})}
    lite, ha = monthly(prices)
    print("Excludes data transfer, ALB LCUs, NAT data processing, CloudWatch, DynamoDB, S3, tax.")
    print(f"ResilientLite 24/7: ${lite:,.2f}/month")
    print(f"HA baseline   24/7: ${ha:,.2f}/month")
    print(f"Reduction: {100 * (1 - lite / ha):.1f}%")
