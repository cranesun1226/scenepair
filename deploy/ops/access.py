"""Generate scoped human operator policies; never create credentials or AWS resources."""

import argparse
import json
import re
from pathlib import Path

UUID = r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"


def document(*statements):
    return {"Version": "2012-10-17", "Statement": list(statements)}


def allow(sid, actions, resources, condition=None):
    value = {"Sid": sid, "Effect": "Allow", "Action": actions, "Resource": resources}
    if condition:
        value["Condition"] = condition
    return value


def policies(account, region, username, instances, bucket, key):
    if not re.fullmatch(r"\d{12}", account) or not re.fullmatch(r"[a-z]{2}-[a-z]+-\d", region):
        raise ValueError("account or region")
    if not re.fullmatch(r"porturun-[a-z0-9-]+", username):
        raise ValueError("operator username")
    prefix = f"arn:aws:lightsail:{region}:{account}:Instance/"
    if not instances or any(not value.startswith(prefix) or not re.fullmatch(UUID, value[len(prefix):]) for value in instances):
        raise ValueError("explicit instance ARNs are required")
    if bucket != f"porturun-recovery-{account}-{region}":
        raise ValueError("recovery bucket")
    if not re.fullmatch(rf"arn:aws:kms:{region}:{account}:key/{UUID}", key):
        raise ValueError("recovery key")
    owner = f"arn:aws:iam::{account}:user/{username}"
    role_names = ("porturun-observe", "porturun-operate", "porturun-recover")
    roles = [f"arn:aws:iam::{account}:role/{name}" for name in role_names]
    topic = f"arn:aws:sns:{region}:{account}:porturun-operations"
    function = f"arn:aws:lambda:{region}:{account}:function:porturun-monitor"
    log_group = f"arn:aws:logs:{region}:{account}:log-group:/aws/lambda/porturun-monitor:*"
    region_only = {"StringEquals": {"aws:RequestedRegion": region}}
    forbidden = {
        "Sid": "ProtectCredentialsRecoveryAndDeletion", "Effect": "Deny", "Resource": "*",
        "Action": ["iam:*", "organizations:*", "s3:DeleteObject", "s3:DeleteObjectVersion", "s3:DeleteBucket",
                   "s3:PutBucketPolicy", "s3:PutBucketAcl", "s3:DeleteBucketPolicy", "kms:DisableKey",
                   "kms:ScheduleKeyDeletion", "kms:PutKeyPolicy", "kms:CreateGrant", "lightsail:Delete*",
                   "cloudformation:DeleteStack", "lambda:DeleteFunction", "sns:DeleteTopic", "cloudwatch:DeleteAlarms"],
    }
    read = [
        allow("ReadLightsailInventory", [f"lightsail:{name}" for name in (
            "GetInstances", "GetInstance", "GetInstanceState", "GetInstanceMetricData", "GetInstancePortStates",
            "GetStaticIp", "GetStaticIps", "GetOperation", "GetOperations", "GetOperationsForResource",
            "GetBundles", "GetBlueprints", "GetRegions", "GetInstanceSnapshots", "GetAutoSnapshots",
            "GetDisks", "GetAlarms", "GetKeyPairs", "GetLoadBalancers", "GetBuckets", "GetCertificates")], "*", region_only),
        # The console loads CDN inventory from its only supported region, us-east-1.
        allow("ReadConsoleDistributionInventory", ["lightsail:GetDistributions"], "*",
              {"StringEquals": {"aws:RequestedRegion": sorted({region, "us-east-1"})}}),
        # Lightsail domain inventory is available only in us-east-1.
        allow("ReadConsoleDomainInventory", ["lightsail:GetDomains"], "*",
              {"StringEquals": {"aws:RequestedRegion": "us-east-1"}}),
        allow("ReadMetrics", ["cloudwatch:DescribeAlarms", "cloudwatch:DescribeAlarmHistory", "cloudwatch:GetMetricData",
                              "cloudwatch:GetMetricStatistics", "cloudwatch:ListMetrics"], "*", region_only),
        allow("ReadMonitorLogs", ["logs:DescribeLogStreams", "logs:GetLogEvents", "logs:FilterLogEvents"], log_group),
        allow("ReadMonitorConfiguration", ["lambda:GetFunctionConfiguration"], function),
        allow("ReadAlertTopic", ["sns:GetTopicAttributes", "sns:ListSubscriptionsByTopic"], topic),
        allow("ReadOperationsStack", ["cloudformation:DescribeStacks", "cloudformation:DescribeStackEvents",
                                       "cloudformation:DescribeStackResources", "cloudformation:ListStackResources",
                                       "cloudformation:GetTemplate"], f"arn:aws:cloudformation:{region}:{account}:stack/porturun-operations/*"),
        allow("ReadStatusWithoutBackups", ["s3:GetObject"], [f"arn:aws:s3:::{bucket}/status/*", f"arn:aws:s3:::{bucket}/monitor/state.json"]),
        allow("ReadAccountCosts", ["ce:GetCostAndUsage", "ce:GetCostForecast", "ce:GetDimensionValues"], "*"),
        allow("ReadAccountBudget", ["budgets:ViewBudget"], f"arn:aws:budgets::{account}:budget/porturun-account-monthly"),
        # CloudShell sessions receive only the permissions of the selected role.
        allow("OwnCloudShell", ["cloudshell:*"], "*", region_only),
    ]
    operate = [
        allow("OperateExplicitHosts", ["lightsail:StartInstance", "lightsail:StopInstance", "lightsail:RebootInstance"], instances),
        allow("RunMonitor", ["lambda:InvokeFunction"], function),
        allow("SendOperationsTest", ["sns:Publish"], topic),
    ]
    recover = [
        allow("ListRecoveryPrefixes", ["s3:ListBucket"], f"arn:aws:s3:::{bucket}",
              {"StringLike": {"s3:prefix": ["backups/*", "status/backup.json"]}}),
        allow("ReadRecoveryObjects", ["s3:GetObject", "s3:GetObjectVersion"],
              [f"arn:aws:s3:::{bucket}/backups/*", f"arn:aws:s3:::{bucket}/status/backup.json"]),
        allow("DecryptOnlyRecoveryKey", ["kms:Decrypt", "kms:DescribeKey"], key),
        allow("OwnRecoveryCloudShell", ["cloudshell:*"], "*", region_only),
    ]
    initial = document(
        allow("ReadMFASetupRequirements", ["iam:GetAccountPasswordPolicy", "iam:ListVirtualMFADevices"], "*"),
        allow("OwnIdentityAndPassword", ["iam:GetUser", "iam:ChangePassword", "iam:GetLoginProfile", "iam:ListMFADevices",
                                         "iam:EnableMFADevice", "iam:ResyncMFADevice", "iam:GetMFADevice"], owner),
        allow("CreateOwnVirtualMFA", ["iam:CreateVirtualMFADevice"], f"arn:aws:iam::{account}:mfa/{username}*"),
        allow("MaintainOwnMFAAfterAuthentication", ["iam:DeactivateMFADevice"], owner,
              {"Bool": {"aws:MultiFactorAuthPresent": "true"}}),
        allow("RemoveOwnUnusedMFAAfterAuthentication", ["iam:DeleteVirtualMFADevice"], f"arn:aws:iam::{account}:mfa/{username}*",
              {"Bool": {"aws:MultiFactorAuthPresent": "true"}}),
        {"Sid": "NeverCreateLongLivedKeysOrModifyPermissions", "Effect": "Deny", "Resource": "*",
         "Action": ["iam:CreateAccessKey", "iam:UpdateAccessKey", "iam:DeleteAccessKey", "iam:Attach*", "iam:Detach*",
                    "iam:Put*Policy", "iam:CreatePolicy*", "iam:CreateRole", "iam:UpdateAssumeRolePolicy", "iam:AddUserToGroup"]},
    )
    grants = document(allow("AssumeOnlyPorturunRolesWithRecentMFA", ["sts:AssumeRole"], roles,
                            {"Bool": {"aws:MultiFactorAuthPresent": "true"}, "NumericLessThanEquals": {"aws:MultiFactorAuthAge": "3600"}}))
    trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"AWS": owner}, "Action": "sts:AssumeRole",
              "Condition": {"Bool": {"aws:MultiFactorAuthPresent": "true"}, "NumericLessThanEquals": {"aws:MultiFactorAuthAge": "3600"}}}]}
    return {"initial-self-mfa": initial, "grant-roles-after-mfa": grants, "role-trust": trust,
            "porturun-observe": document(*read, forbidden), "porturun-operate": document(*read, *operate, forbidden),
            "porturun-recover": document(*recover, forbidden)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config")
    parser.add_argument("output")
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text())
    output = Path(args.output)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, value in policies(**config).items():
        path = output / f"{name}.json"
        path.write_text(json.dumps(value, indent=2) + "\n")
        path.chmod(0o600)


if __name__ == "__main__":
    main()
