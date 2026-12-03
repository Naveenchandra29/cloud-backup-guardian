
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

    identity = f"{bucket}/{key}/{version_id or etag or timestamp}"
    backup_id = hashlib.sha256(identity.encode()).hexdigest()

    try:
        existing = table.get_item(
            Key={"backup_id": backup_id}
        ).get("Item")

        if existing and existing.get("backup_status") == "SUCCESS":
            logger.info("Duplicate upload detected: %s", key)
            return {
                "file_name": key.split("/")[-1],
                "backup_status": "DUPLICATE_SKIPPED",
                "backup_id": backup_id,
                "timestamp": timestamp
            }

        head_args = {"Bucket": bucket, "Key": key}

        if version_id:
            head_args["VersionId"] = version_id

        head = s3.head_object(**head_args)

        # Prevent restored objects from triggering another backup.
        if head.get("Metadata", {}).get("restored-by") == "cloud-backup-guardian":
            logger.info("Skipping restored object: %s", key)
            return {
                "file_name": key.split("/")[-1],
                "backup_status": "RESTORE_OBJECT_SKIPPED",
                "timestamp": timestamp
            }

        file_size = head["ContentLength"]
        source_etag = head.get("ETag", "").strip('"')
        source_version = version_id or head.get("VersionId")

        copy_source = {"Bucket": bucket, "Key": key}

        if source_version:
            copy_source["VersionId"] = source_version

        copy_result = s3.copy_object(
            Bucket=BACKUP_BUCKET,
            Key=key,
            CopySource=copy_source
        )

        backup_version = copy_result.get("VersionId")

        backup_head_args = {
            "Bucket": BACKUP_BUCKET,
            "Key": key
        }

        if backup_version:
            backup_head_args["VersionId"] = backup_version

        backup_head = s3.head_object(**backup_head_args)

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

        if backup_version:
            item["backup_version_id"] = backup_version

        table.put_item(Item=item)

        message = {
            "file_name": key.split("/")[-1],
            "timestamp": item["timestamp"],
            "backup_status": "SUCCESS",
            "file_size": file_size,
            "backup_id": backup_id,
            "backup_version_id": backup_version
        }

        logger.info("Backup successful: %s", key)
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


def restore_file(
    backup_key,
    destination_key=None,
    backup_id=None,
    backup_version_id=None
):
    destination_key = destination_key or backup_key
    timestamp = utc_now()

    try:
        backup_head_args = {
            "Bucket": BACKUP_BUCKET,
            "Key": backup_key
        }

        if backup_version_id:
            backup_head_args["VersionId"] = backup_version_id

        backup_head = s3.head_object(**backup_head_args)

        copy_source = {
            "Bucket": BACKUP_BUCKET,
            "Key": backup_key
        }

        if backup_version_id:
            copy_source["VersionId"] = backup_version_id

        s3.copy_object(
            Bucket=SOURCE_BUCKET,
            Key=destination_key,
            CopySource=copy_source,
            MetadataDirective="REPLACE",
            Metadata={
                "restored-by": "cloud-backup-guardian"
            },
            ContentType=backup_head.get(
                "ContentType",
                "application/octet-stream"
            )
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

        if backup_id:
            table.update_item(
                Key={"backup_id": backup_id},
                UpdateExpression=(
                    "SET recovery_status = :status, "
                    "recovery_timestamp = :timestamp, "
                    "restored_key = :key"
                ),
                ExpressionAttributeValues={
                    ":status": "SUCCESS",
                    ":timestamp": timestamp,
                    ":key": destination_key
                }
            )
            result["backup_id"] = backup_id
        else:
            logger.warning(
                "No backup_id supplied; DynamoDB recovery status not updated."
            )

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

    if event.get("action") == "restore":
        return restore_file(
            backup_key=event["backup_key"],
            destination_key=event.get("destination_key"),
            backup_id=event.get("backup_id"),
            backup_version_id=event.get("backup_version_id")
        )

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
