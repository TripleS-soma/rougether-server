"""단일 보호 환경에서 CI 산출물을 설치하고 양쪽 API를 전환한 후 임시 스택을 삭제한다."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import zipfile

from artifact import locator
from commands import canonical, document, SOURCE, TEMP_STEPS
from infrastructure import ACCOUNT, REGION


def stage_images(folder):
    folder.mkdir(parents=True, exist_ok=True)
    proof = {}
    for app, key in [("user-api", "UserSha"), ("admin-api", "AdminSha")]:
        cid = subprocess.check_output(
            ["docker", "create", "rougether-" + app + ":verified-ci"], text=True
        ).strip()
        try:
            subprocess.run(
                ["docker", "cp", cid + ":/app/app.jar", str(folder / (app + ".jar"))],
                check=True,
            )
        finally:
            subprocess.run(["docker", "rm", cid], stdout=subprocess.DEVNULL, check=True)
        path = folder / (app + ".jar")
        with path.open("rb") as f:
            proof[key] = hashlib.file_digest(f, "sha256").hexdigest()
    with zipfile.ZipFile(folder / "admin-api.jar") as z:
        proof["CssSha"] = hashlib.sha256(
            z.read("BOOT-INF/classes/static/css/admin.css")
        ).hexdigest()
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        print("manifest=" + json.dumps(proof, separators=(",", ":")), file=f)


def encrypt_locator(url, peer):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "peer.pem"
        p.write_bytes(base64.b64decode(peer, validate=True))
        encrypted = subprocess.run(
            [
                "openssl",
                "cms",
                "-encrypt",
                "-binary",
                "-aes-256-cbc",
                "-outform",
                "DER",
                str(p),
            ],
            input=url.encode(),
            capture_output=True,
            check=True,
        ).stdout
        return base64.b64encode(encrypted).decode()


def invoke(ssm, target, params, step, extra=None):
    name, raw = document(step)
    stored = ssm.get_document(Name=name, DocumentVersion="1", DocumentFormat="JSON")
    if canonical(stored["Content"]) != canonical(raw):
        raise RuntimeError("deployment document differs")
    node = target if step in TEMP_STEPS else SOURCE[0]
    values = params | dict(extra or {})
    job = ssm.send_command(
        InstanceIds=[node],
        DocumentName=name,
        DocumentVersion="1",
        TimeoutSeconds=120,
        Parameters={k: [v] for k, v in values.items()},
        Comment="Rougether CI/CD " + step,
    )["Command"]["CommandId"]
    print(step, job, flush=True)
    for _ in range(188):
        time.sleep(5)
        try:
            r = ssm.get_command_invocation(CommandId=job, InstanceId=node)
        except ssm.exceptions.InvocationDoesNotExist:
            continue
        if r["Status"] in ("Pending", "InProgress", "Delayed"):
            continue
        if r["Status"] != "Success":
            sanitized = re.findall(
                r"^RuntimeError: ([a-zA-Z0-9 .:,_()-]{1,140})$",
                r.get("StandardErrorContent", ""),
                re.M,
            )
            raise RuntimeError(
                step
                + " "
                + r["Status"]
                + " "
                + (sanitized[-1] if sanitized else "private invocation available")
            )
        return json.loads(r["StandardOutputContent"])
    raise TimeoutError(step)


def deploy():
    from lifecycle import provision, cleanup
    import boto3

    env = os.environ
    revision = env["GITHUB_SHA"]
    if (
        env["GITHUB_REPOSITORY"] != "TripleS-soma/rougether-server"
        or env["GITHUB_REF"] != "refs/heads/main"
        or not re.fullmatch("[0-9a-f]{40}", revision)
    ):
        raise RuntimeError("unexpected deployment source")
    sess = boto3.Session(region_name=REGION)
    if sess.client("sts").get_caller_identity()["Account"] != ACCOUNT:
        raise RuntimeError("unexpected AWS account")
    ssm, ls, cf = (sess.client(n) for n in ("ssm", "lightsail", "cloudformation"))
    primary = ls.get_instance(instanceName="rougether-fallback-stage")["instance"]
    (source,) = ssm.describe_instance_information(
        Filters=[{"Key": "InstanceIds", "Values": [SOURCE[0]]}]
    )["InstanceInformationList"]
    if (
        source["PingStatus"] != "Online"
        or source["IPAddress"] != SOURCE[2]
        or primary["privateIpAddress"] != SOURCE[2]
        or not primary["supportCode"].endswith("/" + SOURCE[1])
    ):
        raise RuntimeError("unexpected production node")
    manifest = json.loads(env["API_MANIFEST"])
    if set(manifest) != {"UserSha", "AdminSha", "CssSha"} or not all(
        re.fullmatch("[a-f0-9]{64}", s) for s in manifest.values()
    ):
        raise RuntimeError("invalid CI receipt")
    node, machine, ip = provision(cf, ls, ssm, env["TEMPLATE_URL"], revision)
    params = dict(manifest, Release=revision, TempIp=ip, TempMachine=machine)

    def call(step, **extra):
        return invoke(ssm, node, params, step, extra)

    try:
        if call("state")["phase"] != "committed":
            origin = call("key")
            url = locator(env["GH_TOKEN"], env["GITHUB_REPOSITORY"], env["ARTIFACT_ID"])
            call(
                "receive",
                Locator=encrypt_locator(url, origin["peer"]),
                ArchiveSha=env["ARCHIVE_SHA"],
            )
            temp = call("setup")
            src = call("prepare", Peer=temp["peer"])
            call("warm", Peer=src["peer"], Digest=src["sha"])
            call("promote")
        proof = call("audit")
        Path("production-proof.json").write_text(json.dumps(proof) + "\n")
        print(json.dumps(proof), flush=True)
    finally:
        # If rollback or public routing cannot be proven, preserve the reachable
        # slot. A failed health gate must never destroy a host still carrying traffic.
        call("state")
        call("release")
        call("scrub")
        cleanup(cf, ls, ssm, revision, [node])
        print("Temporary instance deleted", flush=True)


if __name__ == "__main__":
    import sys

    if sys.argv[1] == "package":
        stage_images(Path("personal-artifact"))
    elif sys.argv[1] == "coin":
        import boto3
        import datetime

        since = datetime.datetime.fromisoformat(os.environ["COIN_SINCE"])
        age = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - since
        if not datetime.timedelta(0) <= age <= datetime.timedelta(days=7):
            raise ValueError("recent UTC start required")
        session = boto3.Session(region_name=REGION)
        if session.client("sts").get_caller_identity()["Account"] != ACCOUNT:
            raise RuntimeError("unexpected AWS account")
        print(
            json.dumps(
                invoke(
                    session.client("ssm"),
                    None,
                    {"Since": since.strftime("%Y-%m-%d %H:%M:%S")},
                    "coin",
                )
            )
        )
    elif sys.argv[1] == "deploy":
        deploy()
    else:
        raise SystemExit(2)
