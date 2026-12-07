"""운영자가 최초 한 번 등록하는 변경 불가 템플릿, 배포 문서와 두 역할."""

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import quote

from commands import STEPS, canonical, document
from infrastructure import (
    ACCOUNT,
    BUCKET,
    DEPLOY_ROLE,
    ENVIRONMENT,
    PREFIX,
    REGION,
    STACK_ROLE,
    pipeline_policy,
    stack_policy,
    stack_template,
    trust_github,
)

REPO = "TripleS-soma/rougether-server"
ENV_API = f"repos/{REPO}/environments/{ENVIRONMENT}"


def command(*args, missing=None, body=None):
    result = subprocess.run(args, input=body, capture_output=True, text=True)
    if result.returncode:
        if missing and missing in result.stderr:
            return None
        raise RuntimeError(result.stderr[:440])
    return json.loads(result.stdout) if result.stdout.strip() else {}


def aws(*args, missing=None):
    return command(
        "aws", "--region", REGION, "--output", "json", *args, missing=missing
    )


def github(path, *, method="GET", body=None, missing=None):
    opts = ("--input", "-") if body is not None else ()
    return command(
        "gh",
        "api",
        "--method",
        method,
        path,
        *opts,
        missing=missing,
        body=json.dumps(body) if body is not None else None,
    )


def protect_environment():
    reviewer_id = github("users/coldmans")["id"]
    if github(ENV_API, missing="HTTP 404") is None:
        github(
            ENV_API,
            method="PUT",
            body={
                "reviewers": [{"type": "User", "id": reviewer_id}],
                "prevent_self_review": False,
                "deployment_branch_policy": {
                    "protected_branches": False,
                    "custom_branch_policies": True,
                },
                "can_admins_bypass": False,
            },
        )
    env = github(ENV_API)
    reviewers = [
        x["reviewer"]["id"]
        for r in env["protection_rules"]
        if r["type"] == "required_reviewers"
        for x in r["reviewers"]
    ]
    if reviewers != [reviewer_id] or env["deployment_branch_policy"] != {
        "custom_branch_policies": True,
        "protected_branches": False,
    }:
        raise RuntimeError("unexpected GitHub production environment protections")
    endpoint = ENV_API + "/deployment-branch-policies"
    if not github(endpoint)["branch_policies"]:
        github(endpoint, method="POST", body={"name": "main", "type": "branch"})
    branches = github(endpoint)["branch_policies"]
    if [(p["name"], p["type"]) for p in branches] != [("main", "branch")]:
        raise RuntimeError("unexpected production branches")


def role(name, trust, policy):
    args = ("iam", "get-role", "--role-name", name)
    existing = aws(*args, missing="NoSuchEntity")
    if existing is None:
        aws(
            "iam",
            "create-role",
            "--role-name",
            name,
            "--assume-role-policy-document",
            json.dumps(trust),
            "--tags",
            "Key=Project,Value=Rougether",
            "Key=Purpose,Value=ProductionCD",
        )
    elif existing["Role"]["AssumeRolePolicyDocument"] != trust or {
        "Key": "Purpose",
        "Value": "ProductionCD",
    } not in existing["Role"].get("Tags", []):
        raise RuntimeError("unexpected ownership or trust: " + name)
    if aws("iam", "list-attached-role-policies", "--role-name", name)[
        "AttachedPolicies"
    ] or (
        set(aws("iam", "list-role-policies", "--role-name", name)["PolicyNames"])
        - {"ScopedProductionCD"}
    ):
        raise RuntimeError("unexpected policy on " + name)
    aws(
        "iam",
        "put-role-policy",
        "--role-name",
        name,
        "--policy-name",
        "ScopedProductionCD",
        "--policy-document",
        json.dumps(policy),
    )
    stored = aws(
        "iam",
        "get-role-policy",
        "--role-name",
        name,
        "--policy-name",
        "ScopedProductionCD",
    )
    if stored["PolicyDocument"] != policy:
        raise RuntimeError("policy verification failed")


def install(folder):
    if aws("sts", "get-caller-identity")["Account"] != ACCOUNT:
        raise RuntimeError("unexpected AWS account")
    protect_environment()
    primary = aws(
        "lightsail", "get-instance", "--instance-name", "rougether-fallback-stage"
    )["instance"]
    if primary["privateIpAddress"] != "172.26.10.189" or not primary[
        "supportCode"
    ].endswith("/i-065cce0af77626dcf"):
        raise RuntimeError("unexpected production instance")
    template = folder / "template.json"
    raw = json.dumps(stack_template(), sort_keys=True, separators=(",", ":")).encode()
    template.write_bytes(raw)
    aws(
        "cloudformation",
        "validate-template",
        "--template-body",
        "file://" + str(template),
    )
    if (
        aws("s3api", "get-bucket-versioning", "--bucket", BUCKET).get("Status")
        != "Enabled"
    ):
        raise RuntimeError("versioned private template bucket required")
    key = PREFIX + hashlib.sha256(raw).hexdigest() + ".json"
    obj = ("--bucket", BUCKET, "--key", key, "--expected-bucket-owner", ACCOUNT)
    head = aws("s3api", "head-object", *obj, missing="404")
    if head is None:
        aws(
            "s3api",
            "put-object",
            *obj,
            "--body",
            str(template),
            "--if-none-match",
            "*",
            "--server-side-encryption",
            "AES256",
        )
        head = aws("s3api", "head-object", *obj)
    version = head["VersionId"]
    fetched = folder / "fetched.json"
    aws("s3api", "get-object", *obj, "--version-id", version, str(fetched))
    if version == "null" or fetched.read_bytes() != raw:
        raise RuntimeError("published template differs")
    url = f"https://{BUCKET}.s3.{REGION}.amazonaws.com/{key}?versionId=" + quote(
        version, safe=""
    )
    documents = []
    for step in STEPS:
        name, doc = document(step)
        args = (
            "ssm",
            "get-document",
            "--name",
            name,
            "--document-version",
            "1",
            "--document-format",
            "JSON",
        )
        existing = aws(*args, missing="InvalidDocument")
        if existing is None:
            path = folder / "ssm.json"
            path.write_text(doc)
            aws(
                "ssm",
                "create-document",
                "--name",
                name,
                "--document-type",
                "Command",
                "--document-format",
                "JSON",
                "--content",
                "file://" + str(path),
            )
            existing = aws(*args)
        if canonical(existing["Content"]) != canonical(doc):
            raise RuntimeError("document differs: " + name)
        documents.append(name)
    stack_trust = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Principal": {"Service": "cloudformation.amazonaws.com"},
                "Action": "sts:AssumeRole",
            }
        ],
    }
    policy = stack_policy(primary["arn"])
    policy["Statement"].append(
        {
            "Effect": "Allow",
            "Action": ["s3:GetObject", "s3:GetObjectVersion"],
            "Resource": f"arn:aws:s3:::{BUCKET}/{key}",
        }
    )
    role(STACK_ROLE, stack_trust, policy)
    role(DEPLOY_ROLE, trust_github(), pipeline_policy(url, documents))
    subprocess.run(
        [
            "gh",
            "variable",
            "set",
            "ROUGETHER_GREEN_TEMPLATE_URL",
            "-R",
            REPO,
            "--env",
            ENVIRONMENT,
            "--body",
            url,
        ],
        check=True,
    )
    print(
        f"{ENVIRONMENT}: main / coldmans, {len(documents)} verified documents, two scoped roles"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        install(Path(folder))
