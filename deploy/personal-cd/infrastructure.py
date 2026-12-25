"""고정된 Lightsail 스택과 GitHub 운영 환경용 역할의 정책을 생성한다."""

import re
from urllib.parse import urlsplit
from pathlib import Path

ACCOUNT = "940482450790"
REGION = "ap-northeast-2"
ENVIRONMENT = "personal-production"
DEPLOY_ROLE = "rougether-production-github-cd"
STACK_ROLE = "rougether-production-green-stack"
AGENT_ROLE = "RougetherPersonalStageSsmAgent"
STACK = "rougether-api-ephemeral"
TEMP_NAME = "rougether-deploy-green"
BUCKET = "rougether-cutover-940482450790-artifacts"
PREFIX = "production-cd/cloudformation/"
PRIMARY_NODE = "mi-017285f379d04931f"
ROOT = Path(__file__).resolve().parent


def stack_template():
    boot = (ROOT / "temporary_boot.sh").read_text()
    # Build the user data exclusively from this template. CloudFormation Ref
    # accepts only validated activation parameters, and never a shell fragment.
    pieces = re.split("(ACTIVATION_CODE_VALUE|ACTIVATION_ID_VALUE)", boot)
    refs = {
        "ACTIVATION_CODE_VALUE": {"Ref": "ActivationCode"},
        "ACTIVATION_ID_VALUE": {"Ref": "ActivationId"},
    }
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Parameters": {
            "Release": {"Type": "String", "AllowedPattern": "[0-9a-f]{40}"},
            "ActivationId": {"Type": "String", "AllowedPattern": "[0-9a-f-]{36}"},
            "ActivationCode": {
                "Type": "String",
                "NoEcho": True,
                "AllowedPattern": "[a-zA-Z0-9/+_=-]{10,128}",
            },
        },
        "Resources": {
            "TemporaryApi": {
                "Type": "AWS::Lightsail::Instance",
                "Properties": {
                    "InstanceName": TEMP_NAME,
                    "AvailabilityZone": REGION + "a",
                    "BlueprintId": "ubuntu_24_04",
                    "BundleId": "medium_3_0",
                    "Networking": {"Ports": []},
                    "Tags": [
                        {"Key": "Project", "Value": "Rougether"},
                        {"Key": "Purpose", "Value": "TransientBlueGreen"},
                        {"Key": "Release", "Value": {"Ref": "Release"}},
                        {"Key": "Activation", "Value": {"Ref": "ActivationId"}},
                    ],
                    "UserData": {"Fn::Join": ["", [refs.get(p, p) for p in pieces]]},
                },
            }
        },
    }


def statement(actions, resources, conditions=None):
    st = {"Effect": "Allow", "Action": actions, "Resource": resources}
    if conditions:
        st["Condition"] = conditions
    return st


def trust_github():
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {
                    "Federated": f"arn:aws:iam::{ACCOUNT}:oidc-provider/token.actions.githubusercontent.com"
                },
                "Action": "sts:AssumeRoleWithWebIdentity",
                "Condition": {
                    "StringEquals": {
                        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                        "token.actions.githubusercontent.com:sub": "repo:TripleS-soma/rougether-server:environment:"
                        + ENVIRONMENT,
                    }
                },
            }
        ],
    }


def stack_policy(primary_arn):
    instance = f"arn:aws:lightsail:{REGION}:{ACCOUNT}:Instance/*"
    tags = {
        "aws:ResourceTag/Project": "Rougether",
        "aws:ResourceTag/Purpose": "TransientBlueGreen",
    }
    req = {
        "aws:RequestTag/Project": "Rougether",
        "aws:RequestTag/Purpose": "TransientBlueGreen",
    }
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Deny",
                "Action": [
                    "lightsail:StartInstance",
                    "lightsail:DeleteInstance",
                    "lightsail:PutInstancePublicPorts",
                    "lightsail:TagResource",
                    "lightsail:UntagResource",
                ],
                "Resource": primary_arn,
            },
            statement(
                "lightsail:CreateInstances",
                "*",
                {"StringEquals": dict(req, **{"aws:RequestedRegion": REGION})},
            ),
            statement("lightsail:TagResource", instance, {"StringEquals": req}),
            statement(
                [
                    "lightsail:StartInstance",
                    "lightsail:DeleteInstance",
                    "lightsail:PutInstancePublicPorts",
                ],
                instance,
                {"StringEquals": tags},
            ),
            statement(
                [
                    "lightsail:GetInstance",
                    "lightsail:GetInstances",
                    "lightsail:GetInstancePortStates",
                    "lightsail:GetRegions",
                    "lightsail:GetOperation",
                    "lightsail:GetOperations",
                ],
                "*",
                {"StringEquals": {"aws:RequestedRegion": REGION}},
            ),
        ],
    }


def pipeline_policy(template_url, documents):
    stack = f"arn:aws:cloudformation:{REGION}:{ACCOUNT}:stack/{STACK}/*"
    role = f"arn:aws:iam::{ACCOUNT}:role/"
    ssm = f"arn:aws:ssm:{REGION}:{ACCOUNT}:"
    common = {"StringEquals": {"aws:RequestedRegion": REGION}}
    temp = {
        "StringEquals": {
            "ssm:resourceTag/Project": "Rougether",
            "ssm:resourceTag/Purpose": "TransientBlueGreen",
            "aws:RequestedRegion": REGION,
        }
    }
    docs = [ssm + "document/" + name for name in documents]
    return {
        "Version": "2012-10-17",
        "Statement": [
            statement(
                "cloudformation:CreateStack",
                stack,
                {
                    "StringEquals": {
                        "cloudformation:TemplateUrl": template_url,
                        "cloudformation:RoleArn": role + STACK_ROLE,
                        "aws:RequestedRegion": REGION,
                    }
                },
            ),
            statement(
                ["cloudformation:DescribeStacks", "cloudformation:DeleteStack"],
                stack,
                common,
            ),
            statement(
                "iam:PassRole",
                role + STACK_ROLE,
                {
                    "StringEquals": {
                        "iam:PassedToService": "cloudformation.amazonaws.com"
                    }
                },
            ),
            statement(
                "iam:PassRole",
                role + AGENT_ROLE,
                {"StringEquals": {"iam:PassedToService": "ssm.amazonaws.com"}},
            ),
            # 태그가 있는 CreateActivation은 등록에 넘긴 에이전트 역할에서
            # AddTagsToResource도 평가한다. 기존 관리 노드의 태그 변경은 허용하지 않는다.
            statement(
                "ssm:AddTagsToResource",
                role + AGENT_ROLE,
                {
                    "StringEquals": {
                        "aws:RequestTag/Project": "Rougether",
                        "aws:RequestTag/Purpose": "TransientBlueGreen",
                        "aws:RequestedRegion": REGION,
                    },
                    "ForAllValues:StringEquals": {
                        "aws:TagKeys": ["Project", "Purpose", "Release"]
                    },
                },
            ),
            statement(
                "ssm:CreateActivation",
                "*",
                {
                    "StringEquals": {
                        "aws:RequestTag/Project": "Rougether",
                        "aws:RequestTag/Purpose": "TransientBlueGreen",
                        "aws:RequestedRegion": REGION,
                    }
                },
            ),
            statement(
                "ssm:SendCommand",
                docs + [ssm + "managed-instance/" + PRIMARY_NODE],
                common,
            ),
            statement(
                ["ssm:SendCommand", "ssm:DeregisterManagedInstance"],
                ssm + "managed-instance/*",
                temp,
            ),
            statement(
                "lightsail:PutInstancePublicPorts",
                f"arn:aws:lightsail:{REGION}:{ACCOUNT}:Instance/*",
                {
                    "StringEquals": {
                        "aws:ResourceTag/Project": "Rougether",
                        "aws:ResourceTag/Purpose": "TransientBlueGreen",
                        "aws:RequestedRegion": REGION,
                    }
                },
            ),
            statement("ssm:GetDocument", docs, common),
            statement(
                [
                    "ssm:GetCommandInvocation",
                    "ssm:DescribeInstanceInformation",
                    "lightsail:GetInstance",
                    "lightsail:GetInstancePortStates",
                ],
                "*",
                common,
            ),
            statement(
                ["s3:GetObject", "s3:GetObjectVersion"],
                "arn:aws:s3:::" + BUCKET + urlsplit(template_url).path,
            ),
        ],
    }
