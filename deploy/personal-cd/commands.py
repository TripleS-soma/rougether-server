"""내용 해시와 머신 ID로 고정한 개인 AWS 전용 배포 문서를 생성한다."""

import base64
import hashlib
import io
import json
import re
import shlex
from pathlib import Path
import zipfile

SOURCE = ("mi-017285f379d04931f", "i-065cce0af77626dcf", "172.26.10.189")
TEMP_STEPS = {"setup", "warm", "scrub"}
STEPS = (
    "state",
    "coin",
    "key",
    "receive",
    "setup",
    "prepare",
    "warm",
    "promote",
    "audit",
    "release",
    "scrub",
)
HERE = Path(__file__).resolve().parent


def package():
    files = {
        name: HERE / name
        for name in (
            "slot.py",
            "promote.py",
            "handoff.py",
            "verify_coin.sql",
            "source_settings.py",
            "artifact.py",
        )
    }
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for name, path in sorted(files.items()):
            item = zipfile.ZipInfo(name)
            z.writestr(
                item,
                path.read_bytes(),
                compress_type=zipfile.ZIP_DEFLATED,
                compresslevel=9,
            )
    return stream.getvalue()


def contents_digest(raw_zip):
    with zipfile.ZipFile(io.BytesIO(raw_zip)) as archive:
        names = archive.namelist()
        if (
            len(names) != len(set(names))
            or len(names) > 10
            or sum(x.file_size for x in archive.infolist()) > 512000
        ):
            raise ValueError("unexpected document archive")
        records = {n: hashlib.sha256(archive.read(n)).hexdigest() for n in names}
    return hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()


def canonical(raw):
    data = json.loads(raw)
    commands = data["mainSteps"][0]["inputs"]["runCommand"]
    (script,) = commands
    pattern = r"printf '%s' '([A-Za-z0-9+/=]+)' \| base64 -d"
    match = re.search(pattern, script)
    if not match:
        raise ValueError("document payload missing")
    fingerprint = contents_digest(base64.b64decode(match[1], validate=True))
    commands[0] = script[: match.start(1)] + fingerprint + script[match.end(1) :]
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def document(step):
    if step not in STEPS:
        raise ValueError("unknown step")
    machine, ip = (
        ('"$SSM_TempMachine"', '"$SSM_TempIp"') if step in TEMP_STEPS else SOURCE[1:]
    )
    raw = package()
    payload = base64.b64encode(raw).decode()
    params = {"Release": r"^[0-9a-f]{40}$"}
    params.update(
        UserSha=r"^[0-9a-f]{64}$",
        AdminSha=r"^[0-9a-f]{64}$",
        CssSha=r"^[0-9a-f]{64}$",
        TempMachine=r"^i-[0-9a-f]{17}$",
        TempIp=r"^172\.26\.[0-9]{1,3}\.[0-9]{1,3}$",
    )
    if step == "receive":
        params.update(ArchiveSha=r"^[0-9a-f]{64}$", Locator=r"^[a-zA-Z0-9+/=]+$")
    if step in ("prepare", "warm"):
        params["Peer"] = r"^[a-zA-Z0-9+/=]+$"
    if step == "warm":
        params["Digest"] = r"^[0-9a-f]{64}$"
    code = f"""#!/bin/bash
set -Eeuo pipefail
umask 077
ulimit -c 0
token=$(curl --noproxy '*' -fsS --max-time 3 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token)
meta() {{ curl --noproxy '*' -fsS --max-time 3 -H "X-aws-ec2-metadata-token: $token" "http://169.254.169.254/latest/meta-data/$1"; }}
test "$(meta instance-id)" = {machine}
test "$(meta local-ipv4)" = {ip}
test "$SSM_TempIp" != 172.26.10.189
test "$SSM_TempMachine" != i-065cce0af77626dcf
exec 9>/run/rougether-deploy.lock
flock -w 45 9
install -d -m 0700 /run/rougether-green
test "$(findmnt -n -o FSTYPE -T /run/rougether-green)" = tmpfs
folder=/run/rougether-green/tools-{contents_digest(raw)[:16]}
install -d -m 0700 "$folder"
printf '%s' '{payload}' | base64 -d > "$folder/code.zip"
python3 -B -m zipfile -e "$folder/code.zip" "$folder"
exec python3 -B "$folder/promote.py" {step}"""
    if step in ("state", "audit", "coin"):
        # Read-only diagnostics load reviewed sources from stdin, including before first deployment.
        prefix = code.split("exec 9>/run/rougether-deploy.lock", 1)[0]
        loader = """import io, json, os, sys, types, zipfile
archive=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()))
for name in ('handoff','source_settings','slot','promote'):
    module=types.ModuleType(name)
    module.__file__=name+'.py'
    sys.modules[name]=module
    exec(compile(archive.read(name+'.py'),module.__file__,'exec'),module.__dict__)
module.COIN_SQL=archive.read('verify_coin.sql').decode()
print(json.dumps(getattr(module,sys.argv[1])()))"""
        if step == "coin":
            # This diagnostic uses only an aggregate SELECT and the original host identity.
            params = {
                "Since": r"^[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}$"
            }
            prefix = prefix.split('test "$SSM_TempIp"', 1)[0]
            loader = loader.replace(
                "getattr(module,sys.argv[1])()",
                "module.coin_counts(os.environ['SSM_Since'])",
            )
        code = (
            prefix
            + "exec 9</run/rougether-deploy.lock\nflock -s -w 45 9\n"
            + f"printf '%s' '{payload}' | base64 -d | python3 -B -c {shlex.quote(loader)} {step}"
        )
    data = {
        "schemaVersion": "2.2",
        "description": "Rougether single-target blue-green " + step,
        "parameters": {
            k: {"type": "String", "interpolationType": "ENV_VAR", "allowedPattern": pat}
            for k, pat in params.items()
        },
        "mainSteps": [
            {
                "action": "aws:runShellScript",
                "name": "release",
                "inputs": {"timeoutSeconds": "820", "runCommand": [code]},
            }
        ],
    }
    raw = json.dumps(data, separators=(",", ":"))
    assert len(raw.encode()) < 64000
    return "Rougether-CD-" + step + "-" + hashlib.sha256(
        canonical(raw).encode()
    ).hexdigest()[:20], raw
