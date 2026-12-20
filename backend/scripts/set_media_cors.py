"""Set the CORS rule on the private media bucket (S3 PutBucketCors).

    python scripts/set_media_cors.py

Asks for the endpoint and keys (the same values as S3_* in Railway); the keys are not shown
or saved. Prints the rule that was there before, sets ours, then checks it from outside.
"""

import getpass
import json
import os
import sys

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

ORIGINS = ["https://tour-packages.ara4eed21.workers.dev", "http://localhost:5173"]
RULE = {
    "AllowedMethods": ["POST", "PUT"],
    "AllowedOrigins": ORIGINS,
    "AllowedHeaders": ["*"],
    "MaxAgeSeconds": 3600,
}


def ask(name: str, default: str = "", secret: bool = False) -> str:
    if os.environ.get(name):
        return os.environ[name]
    label = f"{name}{f' [{default}]' if default else ''}: "
    value = (getpass.getpass(label) if secret else input(label)).strip() or default
    return value or sys.exit(f"{name} is needed.")


def main() -> None:
    endpoint = ask("S3_ENDPOINT_URL").rstrip("/")
    key_id = ask("S3_ACCESS_KEY_ID")
    secret = ask("S3_SECRET_ACCESS_KEY", secret=True)
    region = ask("S3_REGION", "eu-central-1")
    bucket = ask("S3_PRIVATE_BUCKET", "media-private")
    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=key_id,
        aws_secret_access_key=secret,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    try:
        s3.head_bucket(Bucket=bucket)
        try:
            before = s3.get_bucket_cors(Bucket=bucket)["CORSRules"]
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "NoSuchCORSConfiguration":
                raise
            before = []
        print("Before:", json.dumps(before))
        s3.put_bucket_cors(Bucket=bucket, CORSConfiguration={"CORSRules": [RULE]})
        print("Now:   ", json.dumps(s3.get_bucket_cors(Bucket=bucket)["CORSRules"]))
    except (ClientError, BotoCoreError) as exc:
        sys.exit(f"FAILED: {exc}\nCheck the bucket name, the endpoint and the keys.")

    good = True
    for origin, expected in [*((o, True) for o in ORIGINS), ("https://example.com", False)]:
        r = httpx.options(
            f"{endpoint}/{bucket}/check",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
            timeout=30,
        )
        allowed = r.status_code < 400 and r.headers.get("access-control-allow-origin") in (
            origin,
            "*",
        )
        good &= allowed == expected
        print(
            f"{'PASS' if allowed == expected else 'FAIL'} {origin}: "
            f"{'allowed' if allowed else 'refused'} ({r.status_code})"
        )
    sys.exit(0 if good else 1)


if __name__ == "__main__":
    main()
