#!/usr/bin/env python3
"""Encrypt a PostgreSQL dump and send it to a private Google Drive folder."""

from __future__ import annotations

import base64
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from cryptography.fernet import Fernet


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Required environment variable is missing: {name}")
    return value


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: backup_database_to_drive.py /path/to/database.dump")

    dump_path = Path(sys.argv[1])
    if not dump_path.is_file() or dump_path.stat().st_size == 0:
        raise RuntimeError("Database dump is missing or empty")

    webhook_url = required_env("GOOGLE_DRIVE_WEBHOOK_URL")
    webhook_token = required_env("GOOGLE_DRIVE_WEBHOOK_TOKEN")
    encryption_key = required_env("BACKUP_ENCRYPTION_KEY").encode("ascii")

    parsed = urlparse(webhook_url)
    if parsed.scheme != "https" or parsed.hostname != "script.google.com":
        raise RuntimeError("GOOGLE_DRIVE_WEBHOOK_URL must be an HTTPS Google Apps Script web-app URL")

    cipher = Fernet(encryption_key)
    timestamp = datetime.now(timezone.utc)
    stamp = timestamp.strftime("%Y-%m-%dT%H-%M-%SZ")
    filename = f"azarakhsh-postgresql-{stamp}.dump.enc"

    # Encrypt locally before sending anything to Google Drive.
    encrypted_data = cipher.encrypt(dump_path.read_bytes())
    payload = {
        "token": webhook_token,
        "filename": filename,
        "content_base64": base64.b64encode(encrypted_data).decode("ascii"),
    }

    response = requests.post(
        webhook_url,
        json=payload,
        timeout=(20, 180),
        allow_redirects=False,
    )

    # Apps Script ContentService commonly redirects its response to
    # script.googleusercontent.com. Follow that GET only; the upload POST
    # has already been processed by the web app.
    if response.status_code in (301, 302, 303):
        location = response.headers.get("Location", "")
        redirected_host = urlparse(location).hostname or ""
        if not redirected_host.endswith("googleusercontent.com"):
            raise RuntimeError(
                f"Unexpected Google Apps Script redirect ({response.status_code}); "
                "check the web-app deployment access settings."
            )
        response = requests.get(location, timeout=(20, 60))

    response.raise_for_status()
    try:
        result = response.json()
    except ValueError as exc:
        raise RuntimeError("Google Drive receiver returned a non-JSON response") from exc

    if result.get("ok") is not True:
        raise RuntimeError(f"Google Drive receiver rejected the backup: {result.get('error', 'unknown error')}")

    print(f"Encrypted backup saved to Google Drive: {filename}")
    print(f"Encrypted size: {len(encrypted_data)} bytes")
    print(f"Old backups moved to Trash: {result.get('deleted', 0)}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"BACKUP FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
