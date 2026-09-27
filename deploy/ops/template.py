"""Generate a reviewable CloudFormation template without embedded credentials or email."""

import argparse
import json
from pathlib import Path


def sub(value):
    return {"Fn::Sub": value}


def ref(value):
    return {"Ref": value}


def arn(value):
    return {"Fn::GetAtt": [value, "Arn"]}


def statement(actions, resource, **extra):
    return {"Effect": "Allow", "Action": actions, "Resource": resource, **extra}


def policy(statements):
    return {"Version": "2012-10-17", "Statement": statements}


def template():
    bucket_arn = sub("arn:${AWS::Partition}:s3:::${BackupBucket}")
    writer_resources = [sub("arn:${AWS::Partition}:s3:::${BackupBucket}/backups/*"),
                        sub("arn:${AWS::Partition}:s3:::${BackupBucket}/status/*")]
    expiry = {"Status": "Enabled", "NoncurrentVersionExpiration": {"NoncurrentDays": 60}}
    resources = {
        "RecoveryKey": {"Type": "AWS::KMS::Key", "DeletionPolicy": "Retain", "UpdateReplacePolicy": "Retain",
                        "Properties": {
                            "Description": "Porturun recovery private key; never exported to the application host",
                            "KeySpec": "RSA_3072", "KeyUsage": "ENCRYPT_DECRYPT", "PendingWindowInDays": 30,
                            "KeyPolicy": policy([{"Effect": "Allow",
                                                  "Principal": {"AWS": sub("arn:${AWS::Partition}:iam::${AWS::AccountId}:root")},
                                                  "Action": "kms:*", "Resource": "*"}]),
                        }},
        "BackupBucket": {
            "Type": "AWS::S3::Bucket", "DeletionPolicy": "Retain", "UpdateReplacePolicy": "Retain",
            "Properties": {
                "BucketName": sub("porturun-recovery-${AWS::AccountId}-${AWS::Region}"),
                "PublicAccessBlockConfiguration": {name: True for name in
                                                  ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")},
                "OwnershipControls": {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]},
                "BucketEncryption": {"ServerSideEncryptionConfiguration": [
                    {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]},
                "VersioningConfiguration": {"Status": "Enabled"},
                "LifecycleConfiguration": {"Rules": [
                    {**expiry, "Id": "hourly", "Prefix": "backups/hourly/", "ExpirationInDays": 3},
                    {**expiry, "Id": "daily", "Prefix": "backups/daily/", "ExpirationInDays": 14},
                    {**expiry, "Id": "weekly", "Prefix": "backups/weekly/", "ExpirationInDays": 60},
                    {"Status": "Enabled", "Id": "status-versions", "Prefix": "status/",
                     "NoncurrentVersionExpiration": {"NoncurrentDays": 1}},
                    {"Status": "Enabled", "Id": "monitor-versions", "Prefix": "monitor/",
                     "NoncurrentVersionExpiration": {"NoncurrentDays": 1}},
                    {"Id": "incomplete-uploads", "Status": "Enabled", "Prefix": "",
                     "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}},
                ]},
            },
        },
        "BucketPolicy": {"Type": "AWS::S3::BucketPolicy", "Properties": {
            "Bucket": ref("BackupBucket"), "PolicyDocument": policy([{
                "Effect": "Deny", "Principal": "*", "Action": "s3:*",
                "Resource": [bucket_arn, sub("arn:${AWS::Partition}:s3:::${BackupBucket}/*")],
                "Condition": {"Bool": {"aws:SecureTransport": "false"}},
            }])}},
        "BackupWriter": {"Type": "AWS::IAM::User", "Properties": {
            "UserName": "porturun-backup-writer", "Policies": [{"PolicyName": "only-porturun-backups",
                "PolicyDocument": policy([
                    statement(["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"], writer_resources),
                    statement("s3:ListBucket", bucket_arn, Condition={"StringLike": {"s3:prefix": ["backups/*", "status/*"]}}),
                ])}],
        }},
        "AlertTopic": {"Type": "AWS::SNS::Topic", "Properties": {
            "TopicName": "porturun-operations", "Subscription": [{"Protocol": "email", "Endpoint": ref("AlertEmail")}],
        }},
        "MonitorRole": {"Type": "AWS::IAM::Role", "Properties": {
            "AssumeRolePolicyDocument": policy([{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"},
                                                "Action": "sts:AssumeRole"}]),
            "Policies": [{"PolicyName": "monitor-only", "PolicyDocument": policy([
                statement(["s3:GetObject", "s3:PutObject"], sub("arn:${AWS::Partition}:s3:::${BackupBucket}/monitor/state.json")),
                statement("s3:GetObject", [sub("arn:${AWS::Partition}:s3:::${BackupBucket}/status/host.json"),
                                           sub("arn:${AWS::Partition}:s3:::${BackupBucket}/status/backup.json")]),
                statement("sns:Publish", ref("AlertTopic")),
                statement(["logs:CreateLogStream", "logs:PutLogEvents"],
                          sub("arn:${AWS::Partition}:logs:${AWS::Region}:${AWS::AccountId}:log-group:/aws/lambda/porturun-monitor:*")),
            ])}],
        }},
        "MonitorLog": {"Type": "AWS::Logs::LogGroup", "Properties": {
            "LogGroupName": "/aws/lambda/porturun-monitor", "RetentionInDays": 14,
        }},
        "Monitor": {"Type": "AWS::Lambda::Function", "DependsOn": "MonitorLog", "Properties": {
            "FunctionName": "porturun-monitor", "Runtime": "python3.12", "Handler": "index.handler",
            "Role": arn("MonitorRole"), "MemorySize": 128, "Timeout": 45,
            "Environment": {"Variables": {"BACKUP_BUCKET": ref("BackupBucket"), "ALERT_TOPIC": ref("AlertTopic")}},
            "Code": {"ZipFile": Path(__file__).with_name("monitor.py").read_text()},
        }},
        "MonitorSchedule": {"Type": "AWS::Events::Rule", "Properties": {
            "ScheduleExpression": "rate(5 minutes)", "State": "ENABLED",
            "Targets": [{"Arn": arn("Monitor"), "Id": "PorturunMonitor", "RetryPolicy": {"MaximumRetryAttempts": 1}}],
        }},
        "MonitorInvoke": {"Type": "AWS::Lambda::Permission", "Properties": {
            "FunctionName": ref("Monitor"), "Action": "lambda:InvokeFunction", "Principal": "events.amazonaws.com",
            "SourceArn": arn("MonitorSchedule"),
        }},
        "MonitorErrors": {"Type": "AWS::CloudWatch::Alarm", "Properties": {
            "AlarmName": "porturun-monitor-errors", "Namespace": "AWS/Lambda", "MetricName": "Errors",
            "Dimensions": [{"Name": "FunctionName", "Value": ref("Monitor")}], "Statistic": "Sum",
            "Period": 300, "EvaluationPeriods": 2, "Threshold": 1, "ComparisonOperator": "GreaterThanOrEqualToThreshold",
            "TreatMissingData": "notBreaching", "AlarmActions": [ref("AlertTopic")], "OKActions": [ref("AlertTopic")],
        }},
        "MonthlyBudget": {"Type": "AWS::Budgets::Budget", "Properties": {
            "Budget": {"BudgetName": "porturun-account-monthly", "BudgetType": "COST", "TimeUnit": "MONTHLY",
                       "BudgetLimit": {"Amount": ref("MonthlyBudgetUSD"), "Unit": "USD"},
                       "CostTypes": {"UseAmortized": False, "IncludeCredit": False, "IncludeRefund": False}},
            "NotificationsWithSubscribers": [{
                "Notification": {"NotificationType": kind, "ComparisonOperator": "GREATER_THAN", "Threshold": threshold,
                                 "ThresholdType": "PERCENTAGE"},
                "Subscribers": [{"SubscriptionType": "EMAIL", "Address": ref("AlertEmail")}],
            } for kind, threshold in (("ACTUAL", 80), ("ACTUAL", 100), ("FORECASTED", 100))],
        }},
    }
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": "Porturun private encrypted backups, external monitoring and account cost alerts",
        "Parameters": {
            "AlertEmail": {"Type": "String", "NoEcho": True},
            "MonthlyBudgetUSD": {"Type": "Number", "Default": 55, "MinValue": 1},
        },
        "Resources": resources,
        "Outputs": {"BackupBucket": {"Value": ref("BackupBucket")},
                    "BackupWriter": {"Value": ref("BackupWriter")}, "AlertTopic": {"Value": ref("AlertTopic")},
                    "RecoveryKey": {"Value": arn("RecoveryKey")}},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination")
    arguments = parser.parse_args()
    Path(arguments.destination).write_text(json.dumps(template(), indent=2) + "\n")
