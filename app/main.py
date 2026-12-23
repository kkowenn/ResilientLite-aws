"""ResilientLite demo API. State lives in DynamoDB/S3, never on the instance."""
import os
import time
import urllib.request
import uuid

import boto3
from botocore.exceptions import ClientError
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel

REGION = os.environ["AWS_REGION"]
TABLE = os.environ["TABLE_NAME"]
BUCKET = os.environ["BUCKET_NAME"]
CHAOS_TOKEN = os.environ.get("CHAOS_TOKEN", "")
BOOT_EPOCH = int(os.environ.get("BOOT_EPOCH", "0"))

_table = boto3.resource("dynamodb", region_name=REGION).Table(TABLE)
_s3 = boto3.client("s3", region_name=REGION)


def _imds(path: str) -> str:
    try:
        tok_req = urllib.request.Request(
            "http://169.254.169.254/latest/api/token",
            method="PUT",
            headers={"X-aws-ec2-metadata-token-ttl-seconds": "21600"},
        )
        token = urllib.request.urlopen(tok_req, timeout=2).read().decode()
        req = urllib.request.Request(
            f"http://169.254.169.254/latest/meta-data/{path}",
            headers={"X-aws-ec2-metadata-token": token},
        )
        return urllib.request.urlopen(req, timeout=2).read().decode()
    except Exception:
        return "unknown"


INSTANCE_ID = _imds("instance-id")
AZ = _imds("placement/availability-zone")

app = FastAPI(title="ResilientLite")


class Item(BaseModel):
    value: str


@app.get("/health")
async def health():
    # Liveness only. Deliberately does NOT call DynamoDB/S3: a dependency outage
    # must not cause the instance to be replaced.
    return {"status": "ok", "instance_id": INSTANCE_ID, "az": AZ, "boot_epoch": BOOT_EPOCH}


@app.post("/items", status_code=201)
async def put_item(item: Item):
    item_id = str(uuid.uuid4())
    _table.put_item(
        Item={"id": item_id, "value": item.value, "ts": int(time.time() * 1000), "writer": INSTANCE_ID},
        ConditionExpression="attribute_not_exists(id)",
    )
    return {"id": item_id}


@app.get("/items/{item_id}")
async def get_item(item_id: str):
    resp = _table.get_item(Key={"id": item_id}, ConsistentRead=True)
    if "Item" not in resp:
        raise HTTPException(404, "not found")
    return {k: (int(v) if k == "ts" else v) for k, v in resp["Item"].items()}


@app.put("/blobs/{key}")
async def put_blob(key: str, request: Request):
    _s3.put_object(Bucket=BUCKET, Key=key, Body=await request.body())
    return {"key": key}


@app.get("/blobs/{key}")
async def get_blob(key: str):
    try:
        body = _s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            raise HTTPException(404, "not found")
        raise
    return {"key": key, "size": len(body)}


def _chaos_guard(token: str | None):
    if not CHAOS_TOKEN or token != CHAOS_TOKEN:
        raise HTTPException(404, "not found")


@app.get("/chaos/crash")
async def chaos_crash(x_chaos_token: str | None = Header(default=None)):
    """Kill the process; Docker's restart policy should bring it back."""
    _chaos_guard(x_chaos_token)
    os._exit(1)


@app.get("/chaos/hang")
async def chaos_hang(x_chaos_token: str | None = Header(default=None)):
    """Block the event loop: container stays 'running' but /health stops answering."""
    _chaos_guard(x_chaos_token)
    time.sleep(3600)
