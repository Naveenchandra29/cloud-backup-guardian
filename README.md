# Cloud Backup Guardian

An automated AWS cloud backup and recovery system that securely backs up files uploaded to Amazon S3, tracks backup metadata, sends notifications, and supports file restoration.

## Architecture

![Cloud Backup Guardian Architecture](assets/architecture.png)

- **Amazon S3:** Source and backup storage
- **AWS Lambda:** Automated backup and recovery processing
- **Amazon DynamoDB:** Backup metadata and status tracking
- **Amazon SNS:** Email notifications
- **Amazon CloudWatch:** Monitoring, logs and invocation metrics
- **AWS IAM:** Access control and permissions

## Workflow

1. User uploads a file to the Amazon S3 source bucket.
2. S3 event notification automatically triggers the AWS Lambda function.
3. Lambda reads the uploaded file and copies it to the backup S3 bucket.
4. Backup metadata, including file name, backup status, timestamp and file size, is stored in DynamoDB.
5. Amazon SNS sends an email notification with the backup result.
6. CloudWatch captures Lambda execution logs for monitoring and troubleshooting.

### File Recovery

1. User invokes the Lambda recovery operation.
2. Lambda identifies the requested backup object.
3. The file is copied from the backup S3 bucket to the source S3 bucket.
4. Lambda verifies the restored file.
5. The recovery result is returned to the user.

## Technology Stack

| Category | Technologies |
|---|---|
| Cloud Platform | AWS |
| Storage | Amazon S3 |
| Compute | AWS Lambda (Python) |
| Database | Amazon DynamoDB |
| Notifications | Amazon SNS |
| Monitoring | Amazon CloudWatch |
| Security | AWS IAM |
| Version Control | Git, GitHub |

## Key Features

- Automated file backup using S3 event notifications
- Secure storage across source and backup buckets
- Backup metadata tracking using DynamoDB
- Email notifications through Amazon SNS
- File restoration from backup storage
- Execution monitoring using CloudWatch
- IAM-based access control and permissions

## Project Structure

```text
cloud-backup-guardian/
├── assets/
│   └── architecture.png
├── lambda/
│   ├── lambda_function.py
│   └── README.md
├── screenshots/
│   ├── s3-source.png
│   ├── s3-backup.png
│   ├── lambda-function.png
│   ├── dynamodb-metadata.png
│   ├── sns-notification.png
│   └── file-recovery.png
├── .gitignore
├── LICENSE
└── README.md
```

## Environment Variables

| Variable | Description |
|---|---|
| SOURCE_BUCKET | Original S3 bucket |
| BACKUP_BUCKET | Backup S3 bucket |
| DDB_TABLE | DynamoDB metadata table |
| SNS_TOPIC_ARN | SNS notification topic ARN |

## Testing

Successfully tested:
- Automatic file backup
- Backup metadata storage
- SNS email notifications
- File restoration
- Backup verification

## Project Screenshots

### 1. Source S3 Bucket
![Source S3 Bucket](screenshots/s3-source.png)

### 2. Backup S3 Bucket
![Backup S3 Bucket](screenshots/s3-backup.png)

### 3. Lambda Function Execution
![Lambda Function](screenshots/lambda-function.png)

### 4. DynamoDB Metadata
![DynamoDB Metadata](screenshots/dynamodb-metadata.png)

### 5. SNS Email Notifications
![SNS Notifications](screenshots/sns-notification.png)

### 6. File Recovery Verification
![File Recovery](screenshots/file-recovery.png)

## Author

Naveen Chandra

GitHub: https://github.com/Naveenchandra29
