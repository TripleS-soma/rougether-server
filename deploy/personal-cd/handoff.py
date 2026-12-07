"""임시 앱에 전달하는 설정을 메모리에서만 직렬화하고 수신 호스트의 공개키로 암호화한다."""

import base64
import datetime as dt
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess

SHARED = frozenset(
    (
        "DB_URL",
        "DB_USERNAME",
        "DB_PASSWORD",
        "trust.p12",
        "firebase.credentials-path",
        "firebase.json",
        "asset.s3.bucket",
        "asset.s3.region",
        "asset.public-base-url",
    )
)
APP_FILES = {
    "user-api": SHARED
    | {
        "JWT_SECRET",
        "KAKAO_ADMIN_KEY",
        "APPLE_TEAM_ID",
        "APPLE_KEY_ID",
        "APPLE_PRIVATE_KEY",
        "APPLE_REFRESH_TOKEN_ENC_KEY",
        "llm.api-key",
        "OPERATIONS_WEBEX_BOT_TOKEN",
        "OPERATIONS_WEBEX_ROOM_ID",
        "furniture.lambda.queue-url",
        "asset.s3.purge-versions-on-delete",
        "chat.websocket.allowed-origins",
        "cors.allowed-origins",
    },
    "admin-api": SHARED | {"ADMIN_ORIGIN_SECRET"},
}
DB_HOST = "jdbc:mysql://172.26.10.189:3306/"
BRIDGE_HOST = "jdbc:mysql://172.26.10.189:13306/"
SESSION_FIELDS = {
    "Version",
    "AccessKeyId",
    "SecretAccessKey",
    "SessionToken",
    "Expiration",
}


def fingerprint(cert):
    der = subprocess.check_output(
        ["openssl", "x509", "-in", str(cert), "-outform", "DER"]
    )
    return hashlib.sha256(der).hexdigest()


def validate_session(session, now):
    if set(session) != SESSION_FIELDS or session["Version"] != 1:
        raise ValueError("임시 자격증명 형식 오류")
    if any(
        not isinstance(session[k], str) or not session[k]
        for k in ("AccessKeyId", "SecretAccessKey", "SessionToken")
    ):
        raise ValueError("빈 임시 자격증명")
    expiration = dt.datetime.fromisoformat(session["Expiration"].replace("Z", "+00:00"))
    if not dt.timedelta(minutes=40) < expiration - now <= dt.timedelta(minutes=61):
        raise ValueError("임시 자격증명 유효기간 오류")


def export(config, sessions, revision, recipient_cert, expected_fingerprint, now):
    if (
        not re.fullmatch("[a-f0-9]{40}", revision)
        or fingerprint(recipient_cert) != expected_fingerprint
    ):
        raise ValueError("수신 호스트 식별 불일치")
    apps = {}
    for app, names in APP_FILES.items():
        validate_session(sessions[app], now)
        settings = {}
        folder = config / app
        if folder.is_symlink() or config.is_symlink():
            raise ValueError("운영 설정 경로 오류")
        for name in sorted(names):
            path = folder / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
                raise ValueError("필수 앱 설정 파일 오류")
            value = path.read_bytes()
            if name == "DB_URL":
                url = value.decode()
                if not url.startswith(
                    DB_HOST + "rougether?"
                ) or "sslMode=VERIFY_IDENTITY" not in url.split("?", 1)[1].split("&"):
                    raise ValueError("운영 DB TLS 경로 불일치")
                value = url.replace(DB_HOST, BRIDGE_HOST, 1).encode()
            settings[name] = base64.b64encode(value).decode()
        apps[app] = dict(files=settings, session=sessions[app])
    plaintext = json.dumps(dict(version=1, revision=revision, apps=apps)).encode()
    return subprocess.check_output(
        [
            "openssl",
            "cms",
            "-encrypt",
            "-binary",
            "-aes-256-cbc",
            "-outform",
            "DER",
            str(recipient_cert),
        ],
        input=gzip.compress(plaintext, mtime=0),
    )


def import_bundle(
    ciphertext, digest, recipient_cert, recipient_key, destination, revision, now
):
    if (
        not re.fullmatch("[a-f0-9]{40}", revision)
        or hashlib.sha256(ciphertext).hexdigest() != digest
    ):
        raise ValueError("승인된 릴리스 또는 암호문 해시 불일치")
    if (
        destination.is_symlink()
        or not destination.is_dir()
        or destination.stat().st_mode & 0o077
        or any(destination.iterdir())
    ):
        raise ValueError("비어 있는 비공개 수신 디렉터리가 필요합니다")
    fs = subprocess.check_output(
        ["findmnt", "-no", "FSTYPE", "-T", str(destination)], text=True
    ).strip()
    if fs != "tmpfs" or Path("/proc/swaps").read_text().splitlines()[1:]:
        raise ValueError("설정 저장에는 스왑이 없는 tmpfs가 필요합니다")
    compressed = subprocess.check_output(
        [
            "openssl",
            "cms",
            "-decrypt",
            "-binary",
            "-inform",
            "DER",
            "-recip",
            str(recipient_cert),
            "-inkey",
            str(recipient_key),
        ],
        input=ciphertext,
    )
    data = json.loads(gzip.decompress(compressed))
    if (
        data["version"] != 1
        or data["revision"] != revision
        or set(data["apps"]) != set(APP_FILES)
    ):
        raise ValueError("암호문 릴리스 불일치")
    result = {}
    for app, names in APP_FILES.items():
        block = data["apps"][app]
        if set(block["files"]) != names:
            raise ValueError("전달된 설정 범위 불일치")
        validate_session(block["session"], now)
        result[app] = {
            key: base64.b64decode(value, validate=True)
            for key, value in block["files"].items()
        }
    # 호출자는 신규 0700 tmpfs 작업 디렉터리를 준비한 후, 전체 성공 때만 앱에 마운트한다.
    for app, settings in result.items():
        folder = destination / app
        folder.mkdir(mode=0o700)
        for name, value in settings.items():
            with (folder / name).open("xb") as f:
                f.write(value)
        identity = destination / (app + "-identity")
        identity.mkdir(mode=0o700)
        (identity / "session.json").write_text(json.dumps(data["apps"][app]["session"]))
        (identity / "config").write_text(
            "[default]\nregion = ap-northeast-2\ncredential_process = /bin/cat /run/rougether-identity/session.json\n"
        )
        for path in [*folder.iterdir(), *identity.iterdir()]:
            path.chmod(0o400)
