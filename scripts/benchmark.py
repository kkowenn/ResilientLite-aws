#!/usr/bin/env python3
"""Fault-injection benchmark for ResilientLite.

Scenarios: terminate | container-crash | app-hang | az-failure
For every run it writes N records, injects the fault, polls the public endpoint,
then verifies every record is still readable. Results go to a CSV.

Notes on what is measured:
  downtime_s           first failed probe -> first successful probe served by the recovered system
  detection_s          fault injection -> ASG starts launching a replacement (needs ASG activity; wall-clock
                       comparison, so local clock skew vs AWS adds error)
  launch_to_serving_s  ASG launch start -> first successful probe
az-failure is a SIMULATION: the current AZ's subnet is removed from the ASG, then the instance is terminated.
It is not a real AZ outage.
"""
import argparse
from contextlib import contextmanager, nullcontext
import csv
import datetime as dt
import json
import statistics
import threading
import time
import urllib.request

import boto3


def http(method, url, body=None, headers=None, timeout=2.0):
    data = json.dumps(body).encode() if body is not None else None
    hdrs = dict(headers or {})
    if data:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def probe(endpoint):
    try:
        return http("GET", f"{endpoint}/health", timeout=1.0)
    except Exception:
        return None


def wait_healthy(endpoint, timeout=900):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        h = probe(endpoint)
        if h:
            return h
        time.sleep(2)
    raise SystemExit("endpoint never became healthy")


def fire_and_forget(url, token):
    def go():
        try:
            http("GET", url, headers={"X-Chaos-Token": token}, timeout=1.0)
        except Exception:
            pass
    threading.Thread(target=go, daemon=True).start()


def watch(endpoint, old_id, need_new_instance, t0, timeout, other_az_from=None):
    first_fail = None
    next_update = t0 + 15
    while time.monotonic() - t0 < timeout:
        h = probe(endpoint)
        now = time.monotonic()
        if h is None:
            first_fail = first_fail or now
        elif first_fail is not None and (not need_new_instance or h["instance_id"] != old_id):
            if other_az_from is None or h["az"] not in (other_az_from, "unknown", ""):
                return first_fail, now, h
        if now >= next_update:
            print(f"Waiting for recovery: {now - t0:.0f}s elapsed", flush=True)
            next_update = now + 15
        time.sleep(0.5)
    return first_fail, None, None


def launch_start_after(asg_client, asg_name, since):
    acts = asg_client.describe_scaling_activities(AutoScalingGroupName=asg_name, MaxRecords=10)["Activities"]
    starts = [a["StartTime"] for a in acts if "Launching" in a["Description"] and a["StartTime"] >= since]
    return min(starts) if starts else None


@contextmanager
def simulate_az_failure(ec2, asg, asg_name, old_id, old_az):
    group_args = {"AutoScalingGroupName": asg_name}
    group = asg.describe_auto_scaling_groups(AutoScalingGroupNames=[asg_name])["AutoScalingGroups"][0]
    if not any(i["InstanceId"] == old_id and i["LifecycleState"] == "InService" for i in group["Instances"]):
        raise RuntimeError("The healthy endpoint is not on an InService instance in the selected ASG")
    original_subnets = group["VPCZoneIdentifier"]
    subnets = ec2.describe_subnets(SubnetIds=original_subnets.split(","))["Subnets"]
    if not any(s["AvailabilityZone"] == old_az for s in subnets):
        raise RuntimeError("The current AZ is not in the ASG's configured subnets")
    keep = [s["SubnetId"] for s in subnets if s["AvailabilityZone"] != old_az]
    if not keep:
        raise RuntimeError("At least one subnet in another AZ is required for this test")

    suspended = {p["ProcessName"] for p in group.get("SuspendedProcesses", [])}
    if suspended.intersection({"Launch", "Terminate", "HealthCheck", "ReplaceUnhealthy"}):
        raise RuntimeError("Launch, Terminate, HealthCheck and ReplaceUnhealthy must be active for this test")
    rebalance = {**group_args, "ScalingProcesses": ["AZRebalance"]}
    should_resume = "AZRebalance" not in suspended
    update_attempted = False
    print(f"Simulating loss of {old_az}; original ASG subnets: {original_subnets}", flush=True)
    try:
        if should_resume:
            asg.suspend_processes(**rebalance)
        update_attempted = True
        asg.update_auto_scaling_group(**group_args, VPCZoneIdentifier=",".join(keep))
        deadline = time.monotonic() + 30
        while True:
            current = asg.describe_auto_scaling_groups(AutoScalingGroupNames=[asg_name])["AutoScalingGroups"][0]
            if set(current["VPCZoneIdentifier"].split(",")) == set(keep):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("ASG subnet change did not become visible before fault injection")
            time.sleep(1)
        yield
    finally:
        try:
            if update_attempted:
                asg.update_auto_scaling_group(**group_args, VPCZoneIdentifier=original_subnets)
                print("Original ASG subnets restored", flush=True)
        finally:
            if should_resume:
                asg.resume_processes(**rebalance)


def run_once(args, ec2, asg, run_no):
    print(f"Run {run_no}/{args.runs}: checking endpoint and writing {args.records} records", flush=True)
    before = wait_healthy(args.endpoint)
    old_id, old_az = before["instance_id"], before["az"]

    ids = []
    for i in range(args.records):
        ids.append(http("POST", f"{args.endpoint}/items", {"value": f"run{run_no}-{i}"}, timeout=5)["id"])

    need_new = args.scenario in ("terminate", "az-failure", "app-hang")
    az_test = args.scenario == "az-failure"
    simulation = simulate_az_failure(ec2, asg, args.asg_name, old_id, old_az) if az_test else nullcontext()
    with simulation:
        t0 = time.monotonic()
        wall0 = dt.datetime.now(dt.timezone.utc)

        print(f"Injecting {args.scenario} on {old_id} ({old_az})", flush=True)
        if args.scenario in ("terminate", "az-failure"):
            ec2.terminate_instances(InstanceIds=[old_id])
        elif args.scenario == "container-crash":
            fire_and_forget(f"{args.endpoint}/chaos/crash", args.chaos_token)
        elif args.scenario == "app-hang":
            fire_and_forget(f"{args.endpoint}/chaos/hang", args.chaos_token)

        first_fail, recovered, after = watch(
            args.endpoint, old_id, need_new, t0, args.timeout,
            other_az_from=old_az if az_test else None,
        )

        # Verify persistence while the ASG is still restricted to the other AZ.
        missing = 0
        if recovered is not None:
            for item_id in ids:
                try:
                    http("GET", f"{args.endpoint}/items/{item_id}", timeout=5)
                except Exception:
                    missing += 1

    row = {"scenario": args.scenario, "run": run_no, "old_instance": old_id, "old_az": old_az,
           "records_written": len(ids)}
    if recovered is None or first_fail is None:
        row.update(new_instance="", new_az="", time_to_first_failure_s="", downtime_s="TIMEOUT",
                   detection_s="", launch_to_serving_s="", records_missing="")
        return row

    detection = launch_to_serving = ""
    if need_new:
        launch = launch_start_after(asg, args.asg_name, wall0 - dt.timedelta(seconds=5))
        if launch:
            serving_wall = wall0 + dt.timedelta(seconds=recovered - t0)
            detection = round((launch - wall0).total_seconds(), 1)
            launch_to_serving = round((serving_wall - launch).total_seconds(), 1)

    row.update(new_instance=after["instance_id"], new_az=after["az"],
               time_to_first_failure_s=round(first_fail - t0, 1),
               downtime_s=round(recovered - first_fail, 1),
               detection_s=detection, launch_to_serving_s=launch_to_serving,
               records_missing=missing)
    print(f"Recovered on {after['instance_id']} ({after['az']}) in {recovered - t0:.1f}s", flush=True)
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scenario", required=True, choices=["terminate", "container-crash", "app-hang", "az-failure"])
    p.add_argument("--endpoint", required=True, help="e.g. http://1.2.3.4 (terraform output endpoint)")
    p.add_argument("--asg-name", default="resilientlite-asg")
    p.add_argument("--region", default="ap-southeast-1")
    p.add_argument("--runs", type=int, default=10)
    p.add_argument("--records", type=int, default=20)
    p.add_argument("--timeout", type=int, default=900)
    p.add_argument("--cooldown", type=int, default=30)
    p.add_argument("--chaos-token", default="", help="needed for container-crash and app-hang")
    p.add_argument("--out", default="results.csv")
    args = p.parse_args()

    if args.scenario in ("container-crash", "app-hang") and not args.chaos_token:
        p.error("--chaos-token required (set var.chaos_token in Terraform)")

    ec2 = boto3.client("ec2", region_name=args.region)
    asg = boto3.client("autoscaling", region_name=args.region)

    rows = []
    for n in range(1, args.runs + 1):
        row = run_once(args, ec2, asg, n)
        rows.append(row)
        print(f"run {n}/{args.runs}: downtime={row['downtime_s']}s missing={row['records_missing']}", flush=True)
        time.sleep(args.cooldown)

    fields = ["scenario", "run", "old_instance", "new_instance", "old_az", "new_az", "time_to_first_failure_s",
              "downtime_s", "detection_s", "launch_to_serving_s", "records_written", "records_missing"]
    with open(args.out, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if f.tell() == 0:
            w.writeheader()
        w.writerows(rows)

    ok = [r["downtime_s"] for r in rows if isinstance(r["downtime_s"], float)]
    if ok:
        print(f"\n{args.scenario}: n={len(ok)} min={min(ok)} median={statistics.median(ok)} max={max(ok)}")
    lost = sum(r["records_missing"] for r in rows if isinstance(r["records_missing"], int))
    print(f"records lost across all runs: {lost}")


if __name__ == "__main__":
    main()
