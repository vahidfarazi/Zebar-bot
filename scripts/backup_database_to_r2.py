#!/usr/bin/env python3
"""Encrypt a PostgreSQL dump and store it in Cloudflare R2."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3
from cryptography.fernet import Fernet


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Required environment variable is missing: {name}")
    return value


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: backup_database_to_r2.py /path/to/database.dump")

    dump_path = Path(sys.argv[1])
    if not dump_path.is_file() or dump_path.stat().st_size == 0:
        raise RuntimeError("Database dump is missing or empty")

    account_id = required_env("R2_ACCOUNT_ID")
    access_key = required_env("R2_ACCESS_KEY_ID")
    secret_key = required_env("R2_SECRET_ACCESS_KEY")
    bucket = required_env("R2_BUCKET")
    encryption_key = required_env("BACKUP_ENCRYPTION_KEY").encode("ascii")

    cipher = Fernet(encryption_key)
    timestamp = datetime.now(timezone.utc)
    stamp = timestamp.strftime("%Y-%m-%dT%H-%M-%SZ")
    object_key = f"azarakhsh/postgresql/{timestamp:%Y/%m/%d}/backup-{stamp}.dump.enc"

    # Encrypt before the file leaves the GitHub runner.
    encrypted_data = cipher.encrypt(dump_path.read_bytes())

    client = boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
    )

    client.put_object(
        Bucket=bucket,
        Key=object_key,
        Body=encrypted_data,
        ContentType="application/octet-stream",
        Metadata={
            "backup": "postgresql",
            "project": "azarakhsh",
            "encrypted": "fernet",
        },
    )
    print(f"Encrypted backup uploaded: {object_key}")
    print(f"Encrypted size: {len(encrypted_data)} bytes")

    # Keep the most recent 30 days. Only objects in this backup prefix are touched.
    cutoff = timestamp - timedelta(days=30)
    paginator = client.get_paginator("list_objects_v2")
    deleted = 0
    for page in paginator.paginate(Bucket=bucket, Prefix="azarakhsh/postgresql/"):
        for item in page.get("Contents", []):
            key = item["Key"]
            modified = item["LastModified"]
            if key != object_key and modified < cutoff:
                client.delete_object(Bucket=bucket, Key=key)
                deleted += 1

    print(f"Old backups deleted: {deleted}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"BACKUP FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
