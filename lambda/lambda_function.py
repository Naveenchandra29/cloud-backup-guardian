import os
import json
import boto3
import hashlib
import logging
from datetime import datetime, timezone
from urllib.parse import unquote_plus
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")
sns = boto3.client("sns")

SOURCE_BUCKET = os.environ["SOURCE_BUCKET"]
BACKUP_BUCKET = os.environ["BACKUP_BUCKET"]
DDB_TABLE = os.environ["DDB_TABLE"]
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")

table = dynamodb.Table(DDB_TABLE)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def notify(message):
    if not SNS_TOPIC_ARN:
        logger.info("SNS_TOPIC_ARN not configured; notification skipped.")
        return

    sns.publish(
        TopicArn=SNS_TOPIC_ARN,
        Subject="Cloud Backup Guardian Notification",
        Message=json.dumps(message, indent=2)
    )


def backup_file(bucket, key, event_time=None, version_id=None, etag=None):
    timestamp = event_time or utc_now()

    # Generate a stable ID to identify duplicate upload events.
    identity = f"{bucket}/{key}/{version_id or etag or timestamp}"
    backup_id = hashlib.sha256(identity.encode()).hexdigest()

    # Check whether this exact upload was already backed up successfully.
    try:
        existing = table.get_item(Key={"backup_id": backup_id}).get("Item")

        if existing and existing.get("backup_status") == "SUCCESS":
            logger.info("Duplicate upload detected: %s", key)
            return {
                "file_name": key.split("/")[-1],
                "backup_status": "DUPLICATE_SKIPPED",
                "backup_id": backup_id,
                "timestamp": timestamp
            }

    except ClientError:
        logger.exception("DynamoDB duplicate-check failed")

    try:
        head = s3.head_object(Bucket=bucket, Key=key)
        file_size = head["ContentLength"]
        source_etag = head.get("ETag", "").strip('"')
        source_version = version_id or head.get("VersionId")

        copy_source = {"Bucket": bucket, "Key": key}

        if source_version:
            copy_source["VersionId"] = source_version

        # Copy file to the backup bucket.
        s3.copy_object(
            Bucket=BACKUP_BUCKET,
            Key=key,
            CopySource=copy_source
        )

        # Verify that the backup object exists and has the expected size.
        backup_head = s3.head_object(
            Bucket=BACKUP_BUCKET,
            Key=key
        )

        if backup_head["ContentLength"] != file_size:
            raise Exception("Backup verification failed: file size mismatch")

        item = {
            "backup_id": backup_id,
            "file_name": key.split("/")[-1],
            "source_key": key,
            "backup_key": key,
            "source_bucket": bucket,
            "backup_bucket": BACKUP_BUCKET,
            "upload_time": timestamp,
            "timestamp": utc_now(),
            "backup_status": "SUCCESS",
            "recovery_status": "NOT_RECOVERED",
            "file_size": file_size,
            "etag": source_etag
        }

        if source_version:
            item["source_version_id"] = source_version

        table.put_item(Item=item)

        logger.info("Backup successful: %s", key)

        message = {
            "file_name": key.split("/")[-1],
            "timestamp": item["timestamp"],
            "backup_status": "SUCCESS",
            "file_size": file_size
        }

        notify(message)

        return message

    except Exception as error:
        logger.exception("Backup failed for %s", key)

        failure_item = {
            "backup_id": backup_id,
            "file_name": key.split("/")[-1],
            "source_key": key,
            "source_bucket": bucket,
            "backup_bucket": BACKUP_BUCKET,
            "upload_time": timestamp,
            "timestamp": utc_now(),
            "backup_status": "FAILED",
            "recovery_status": "NOT_RECOVERED",
            "error_message": str(error)
        }

        table.put_item(Item=failure_item)

        notify({
            "file_name": key.split("/")[-1],
            "timestamp": failure_item["timestamp"],
            "backup_status": "FAILED",
            "error": str(error)
        })

        raise


def restore_file(backup_key, destination_key=None):
    destination_key = destination_key or backup_key
    timestamp = utc_now()

    try:
        # Check that the backup object exists.
        backup_head = s3.head_object(
            Bucket=BACKUP_BUCKET,
            Key=backup_key
        )

        # Restore by copying from backup bucket into source bucket.
        s3.copy_object(
            Bucket=SOURCE_BUCKET,
            Key=destination_key,
            CopySource={
                "Bucket": BACKUP_BUCKET,
                "Key": backup_key
            }
        )

        restored_head = s3.head_object(
            Bucket=SOURCE_BUCKET,
            Key=destination_key
        )

        if restored_head["ContentLength"] != backup_head["ContentLength"]:
            raise Exception("Recovery verification failed: size mismatch")

        result = {
            "file_name": destination_key.split("/")[-1],
            "timestamp": timestamp,
            "backup_status": "EXISTING_BACKUP",
            "recovery_status": "SUCCESS",
            "file_size": restored_head["ContentLength"]
        }

        logger.info("Recovery successful: %s", destination_key)

        notify(result)

        return result

    except Exception as error:
        logger.exception("Recovery failed")

        notify({
            "file_name": destination_key.split("/")[-1],
            "timestamp": utc_now(),
            "backup_status": "EXISTING_BACKUP",
            "recovery_status": "FAILED",
            "error": str(error)
        })

        raise


def lambda_handler(event, context):
    logger.info("Received event: %s", json.dumps(event))

    # Manual recovery mode via Lambda test event.
    if event.get("action") == "restore":
        backup_key = event["backup_key"]
        destination_key = event.get("destination_key", backup_key)

        return restore_file(backup_key, destination_key)

    # Process S3 upload events.
    records = event.get("Records", [])
    results = []

    for record in records:
        if record.get("eventSource") != "aws:s3":
            continue

        bucket = record["s3"]["bucket"]["name"]
        key = unquote_plus(record["s3"]["object"]["key"])
        event_time = record.get("eventTime")
        version_id = record["s3"]["object"].get("versionId")
        etag = record["s3"]["object"].get("eTag")

        result = backup_file(
            bucket=bucket,
            key=key,
            event_time=event_time,
            version_id=version_id,
            etag=etag
        )

        results.append(result)

    return {
        "statusCode": 200,
        "body": json.dumps(results)
    }
