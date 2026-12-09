"""Durable, per-case snapshots preserving LangGraph's SQLite checkpoint semantics."""
from contextlib import contextmanager
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import time
from uuid import uuid4
import zlib

import boto3
from botocore.exceptions import ClientError


class CaseConflict(ValueError):
    pass


class CaseForbidden(PermissionError):
    pass


# Longer than the hosted web request deadline. A stale writer cannot publish after
# its lease expires. A disconnected request can finish without another worker
# committing a competing revision.
LEASE_SECONDS = 300
# Leave space for DynamoDB attribute names, IDs and lease metadata.
MAX_SNAPSHOT_BYTES = 350 * 1024


def _table():
    return boto3.resource("dynamodb").Table(os.environ["ACCOR_CASE_TABLE"])


def _conditional(error):
    return error.response["Error"]["Code"] == "ConditionalCheckFailedException"


@contextmanager
def case_db(thread, local_path, *, owner=None, write=True, optimistic=False):
    if not os.getenv("ACCOR_CASE_TABLE"):
        yield Path(local_path), lambda: None
        return

    table = _table()
    key = {"case_id": thread}
    token = str(uuid4())
    now = int(time.time())
    claimed = False
    if write and not optimistic:
        try:
            condition = "(attribute_not_exists(#lease) OR #until < :now)"
            values = {":token": token, ":expires": now + LEASE_SECONDS, ":now": now}
            update = "SET #lease = :token, #until = :expires"
            names = {"#owner": "owner", "#lease": "lease", "#until": "lease_until"}
            if owner is None:
                condition += " AND attribute_not_exists(#owner)"
            else:
                # Claim case ownership atomically with the first write lease.
                condition += " AND ((attribute_not_exists(#owner) AND attribute_not_exists(#snapshot) AND attribute_not_exists(#lease)) OR #owner = :owner)"
                update += ", #owner = if_not_exists(#owner, :owner)"
                names["#snapshot"] = "snapshot"
                values[":owner"] = owner
            record = table.update_item(Key=key,
                                       UpdateExpression=update,
                                       ConditionExpression=condition,
                                       ExpressionAttributeNames=names,
                                       ExpressionAttributeValues=values,
                                       ReturnValues="ALL_NEW")["Attributes"]
            claimed = True
        except ClientError as error:
            if _conditional(error):
                existing = table.get_item(Key=key, ConsistentRead=True).get("Item", {})
                if existing.get("owner") != owner:
                    raise CaseForbidden("This case belongs to a different session.") from None
                raise CaseConflict("This case is already processing a turn. Refresh before retrying.") from None
            raise
    else:
        record = table.get_item(Key=key, ConsistentRead=True).get("Item", {})
        if record and record.get("owner") != owner:
            raise CaseForbidden("This case belongs to a different session.")

    try:
        with TemporaryDirectory(prefix="accor-case-") as directory:
            path = Path(directory) / "case.sqlite"
            if record.get("snapshot"):
                path.write_bytes(zlib.decompress(bytes(record["snapshot"])))

            saved = bytes(record["snapshot"]) if record.get("snapshot") else None

            def persist():
                nonlocal saved
                if not write or not path.exists():
                    return
                snapshot = zlib.compress(path.read_bytes())
                if len(snapshot) > MAX_SNAPSHOT_BYTES:
                    # shortcut: bounded demo checkpoint, migrate snapshots to versioned
                    # object storage for long-running/large production conversations.
                    raise CaseConflict("This conversation has reached the demo's storage limit. Start a new chat.")
                now = int(time.time())
                names = {"#snapshot": "snapshot", "#version": "version", "#lease": "lease"}
                values = {":snapshot": snapshot, ":next": str(uuid4())}
                update = "SET #snapshot = :snapshot, #version = :next"
                if optimistic:
                    # Optional suggestions can run on a private copy while a new
                    # message executes. Publish only the unchanged, idle case.
                    condition = "attribute_not_exists(#lease)"
                    if "version" in record:
                        condition += " AND #version = :prior"
                        values[":prior"] = record["version"]
                    else:
                        condition += " AND attribute_not_exists(#version)"
                    names["#owner"] = "owner"
                    if owner is None:
                        condition += " AND attribute_not_exists(#owner)"
                    elif record:
                        condition += " AND #owner = :owner"
                        values[":owner"] = owner
                    else:
                        condition += " AND attribute_not_exists(#owner) AND attribute_not_exists(#snapshot)"
                        update += ", #owner = :owner"
                        values[":owner"] = owner
                else:
                    # Even if already persisted, renew and fence before external delivery.
                    names["#until"] = "lease_until"
                    values.update({":expires": now + LEASE_SECONDS, ":token": token, ":now": now})
                    condition = "#lease = :token AND #until >= :now"
                    update += ", #until = :expires"
                try:
                    table.update_item(Key=key, UpdateExpression=update,
                                      ConditionExpression=condition,
                                      ExpressionAttributeNames=names,
                                      ExpressionAttributeValues=values)
                except ClientError as error:
                    if _conditional(error):
                        if optimistic:
                            raise CaseConflict("The conversation changed. Request suggestions again.") from None
                        raise CaseConflict("Case processing expired. Refresh before retrying.") from None
                    raise
                saved = snapshot

            yield path, persist
            if write and path.exists() and zlib.compress(path.read_bytes()) != saved:
                persist()
    finally:
        if claimed:
            try:
                table.update_item(Key=key, UpdateExpression="REMOVE #lease, #until",
                                  ConditionExpression="#lease = :token",
                                  ExpressionAttributeNames={"#lease": "lease", "#until": "lease_until"},
                                  ExpressionAttributeValues={":token": token})
            except ClientError as error:
                if not _conditional(error):
                    # Snapshot may already be committed. Keep the lease until its
                    # bounded expiry; an unavailable store cannot unlock safely.
                    raise
