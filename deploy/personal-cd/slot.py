"""고정된 두 서울 Lightsail 노드에서만 실행하는 블루그린 배포 구성."""

import base64
import configparser
import datetime as dt
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import ssl
import subprocess
import urllib.request

from source_settings import validated

ORIGIN = "172.26.10.189"
GREEN = os.environ.get("SSM_TempIp", "")
BASE = Path("/var/lib/rougether-personal-cutover")
RAM = Path("/run/rougether-green")
JARS = BASE / "api-releases" / os.environ.get("SSM_Release", "") / "jars"
APPS = {"user-api": (8080, "/api/v1/health"), "admin-api": (8081, "/admin/health")}
HASHES = {
    app + ".jar": os.environ.get(key, "")
    for app, key in [("user-api", "SSM_UserSha"), ("admin-api", "SSM_AdminSha")]
}
CSS = os.environ.get("SSM_CssSha", "")
JRE = "eclipse-temurin@sha256:f9e65324a37f28209ce7dd0e5149a7aa954520ed936fb87813cf6ded2400a112"
HAP = "haproxy@sha256:7816a9801a6846b912bc37e48529808e2fa87c3c47992441940f68e393ebcfeb"
NET = "rougether-release_clients"
RELEASE = os.environ.get("SSM_Release", "")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(*args, data=None, timeout=90):
    # 운영 환경값이나 명령 인자가 예외/SSM에 노출되지 않게 한다.
    proc = subprocess.run(
        list(map(str, args)),
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )
    require(
        proc.returncode == 0,
        f"{Path(args[0]).name} {str(args[1]).split('/')[-1][:32]} failed ({proc.returncode})",
    )
    return proc.stdout


def docker(*args, **kw):
    return run("docker", *args, **kw)


def inspect(name):
    return json.loads(docker("inspect", name))[0]


def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
        return h.hexdigest()


def now():
    return dt.datetime.now(dt.timezone.utc)


def config():
    state = BASE / "serving"
    selection = (state / "accepted-writes").read_bytes()
    require(
        selection == (state / "selection").read_bytes()
        and not any((state / n).exists() for n in ("sealing", "sealed")),
        "writer changed",
    )
    token = selection.decode().split()[2]
    require(re.fullmatch("[a-f0-9]{64}", token), "unknown config revision")
    return BASE / "release-config" / token


def local_cert(ip):
    if not (RAM / "key.pem").exists():
        run(
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:3072",
            "-nodes",
            "-days",
            "2",
            "-subj",
            "/CN=" + ip,
            "-addext",
            "subjectAltName=IP:" + ip,
            "-addext",
            "extendedKeyUsage=serverAuth,clientAuth",
            "-keyout",
            RAM / "key.pem",
            "-out",
            RAM / "cert.pem",
        )
    run("openssl", "x509", "-in", RAM / "cert.pem", "-noout", "-checkend", "3600")
    (RAM / "tls.pem").write_bytes(
        (RAM / "cert.pem").read_bytes() + (RAM / "key.pem").read_bytes()
    )
    return base64.b64encode((RAM / "cert.pem").read_bytes()).decode()


def peer():
    encoded = os.environ["SSM_Peer"]
    require(100 <= len(encoded) <= 3300, "peer certificate size")
    value = base64.b64decode(encoded, validate=True)
    require(
        len(value) < 2400
        and value.count(b"-----BEGIN CERTIFICATE-----") == 1
        and b"PRIVATE" not in value,
        "peer certificate",
    )
    (RAM / "peer.pem").write_bytes(value)
    return RAM / "peer.pem"


def sessions():
    base = BASE / "runtime-identity"
    require(
        digest(base / "aws_signing_helper")
        == "3553fdc515e5682541a9ebdd37031ec7f461169aa13ccbb6fbd5b7259644113d",
        "credential helper digest",
    )
    result = {}
    for app in APPS:
        role = app.split("-")[0]
        c = configparser.ConfigParser()
        c.read(base / role / "config")
        args = shlex.split(c["default"]["credential_process"])
        require(
            args[0] == "/usr/local/bin/aws_signing_helper"
            and args[-2:] == ["--session-duration", "3600"]
            and args[args.index("--role-arn") + 1]
            == "arn:aws:iam::940482450790:role/rougether-personal-" + app,
            "role scope changed",
        )
        args = [
            a.replace("/run/rougether-identity/", str(base / role) + "/")
            for a in args[1:]
        ]
        result[app] = json.loads(run(base / "aws_signing_helper", *args))
    return result


def flags():
    env = dict(
        line.split("=", 1)
        for line in (BASE / "serving/user-settings.env").read_text().splitlines()
        if line
    )
    require(
        validated(env) == env and env.get("BILLING_COIN_FALLBACK_ENABLED") != "false",
        "unexpected live flags",
    )
    return dict(env, BILLING_COIN_FALLBACK_ENABLED="true")


def transfer_server():
    files = {name: JARS / name for name in HASHES}
    files.update(
        {"settings.cms": RAM / "settings.cms", "flags.json": RAM / "flags.json"}
    )

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            path = files.get(self.path[1:])
            if self.client_address[0] != GREEN or path is None:
                self.send_error(403)
                return
            with path.open("rb") as f:
                self.send_response(200)
                self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
                self.end_headers()
                shutil.copyfileobj(f, self.wfile)

    server = http.server.ThreadingHTTPServer((ORIGIN, 18440), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(RAM / "cert.pem", RAM / "key.pem")
    ctx.load_verify_locations(RAM / "peer.pem")
    ctx.verify_mode = ssl.CERT_REQUIRED
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.serve_forever()


def pull(name, target):
    ctx = ssl.create_default_context(cafile=str(RAM / "peer.pem"))
    ctx.load_cert_chain(RAM / "cert.pem", RAM / "key.pem")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx)
    )
    with (
        opener.open(f"https://{ORIGIN}:18440/{name}", timeout=30) as r,
        target.open("wb") as f,
    ):
        shutil.copyfileobj(r, f)


def container(name, image, args, command):
    docker(
        "run",
        "-d",
        "--name",
        name,
        "--label",
        "rougether.rollout=" + RELEASE,
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--ulimit",
        "core=0",
        *args,
        image,
        *command,
        timeout=160,
    )


def mount(path, target):
    require(path.exists(), "missing mount " + target)
    return [
        "--mount",
        "type=bind,source=" + str(path) + ",target=" + target + ",readonly",
    ]


def haproxy(name, root, config, network, tls=False, restart=False):
    root.mkdir(exist_ok=True, parents=True)
    file = root / (name + ".cfg")
    file.write_text(config)
    args = [
        "--network",
        network,
        "--memory",
        "48m",
        "--user",
        "0:0",
        *mount(file, "/etc/haproxy.cfg"),
    ]
    if tls:
        args += mount(RAM / "tls.pem", "/etc/slot.pem") + mount(
            RAM / "peer.pem", "/etc/peer.pem"
        )
    if restart:
        args += ["--restart", "unless-stopped"]
    container(name, HAP, args, ["haproxy", "-W", "-db", "-f", "/etc/haproxy.cfg"])


def run_app(app, temp, root, settings, env):
    name = ("rt-temp-" if temp else "rt-live-" + RELEASE[:16] + "-") + app
    port = APPS[app][0]
    jar = (root if temp else JARS) / (app + ".jar")
    require(digest(jar) == HASHES[jar.name], "application digest")
    user = app == "user-api"
    opts = dict(
        SPRING_PROFILES_ACTIVE="mysql",
        SPRING_CONFIG_IMPORT="configtree:/run/rougether/config/",
        SPRING_FLYWAY_ENABLED="false",
        ROUGETHER_BOTS_ENABLED="false",
        AI_USERS_ENABLED="false",
        AI_SERVICE_ENABLED="false",
        AWS_EC2_METADATA_DISABLED="true",
        AWS_CONFIG_FILE="/run/rougether-identity/config",
        AWS_PROFILE="default",
        AWS_REGION="ap-northeast-2",
        AWS_SHARED_CREDENTIALS_FILE="/dev/null",
        JAVA_TOOL_OPTIONS=f"-Xmx{512 if user else 384}m -XX:ReservedCodeCacheSize=128m -XX:MaxMetaspaceSize=256m -XX:MaxDirectMemorySize=64m",
    )
    args = [
        "--memory",
        "1280m" if user else "768m",
        "--tmpfs",
        "/tmp:size=96m,mode=1777",
        *mount(jar, "/app/app.jar"),
        *mount(settings / app, "/run/rougether/config"),
    ]
    if user:
        opts.update(env)
    else:
        opts.update(ADMIN_SEED_ENABLED="false")
    if temp:
        # 두 JVM이 함께 시작하는 단기 임시 서버에서 초기 JIT 부하를 제한한다.
        opts["JAVA_TOOL_OPTIONS"] += " -XX:TieredStopAtLevel=1"
        for key in (
            "FURNITURE_LAMBDA_DISPATCH_ENABLED",
            "BILLING_WORKER_ENABLED",
            "LOGIN_GIFT_RETRY_ENABLED",
            "CHAT_CLEANUP_ENABLED",
            "FEED_CLEANUP_ENABLED",
            "MARKET_ENGINE_ENABLED",
        ):
            if user:
                opts[key] = "false"
        if not user:
            opts["ADMIN_NOTIFICATION_CAMPAIGNS_DISPATCH_ENABLED"] = "false"
        args += [
            "--network",
            "bridge",
            "-p",
            f"127.0.0.1:{port}:{port}",
            "--log-driver",
            "none",
            *mount(settings / (app + "-identity"), "/run/rougether-identity"),
        ]
    else:
        args += [
            "--network",
            NET,
            "--ip",
            "172.29.242." + ("2" if user else "3"),
            "--restart",
            "unless-stopped",
            "--log-driver",
            "local",
            "--log-opt",
            "max-size=8m",
            "--log-opt",
            "max-file=3",
            *mount(
                BASE / "runtime-identity" / app.split("-")[0], "/run/rougether-identity"
            ),
            *mount(
                BASE / "runtime-identity/aws_signing_helper",
                "/usr/local/bin/aws_signing_helper",
            ),
        ]
    for key, value in opts.items():
        args += ["--env", key + "=" + value]
    command = ["java", "-jar", "/app/app.jar"]
    if temp:
        log = root / (app + ".startup")
        log.touch(mode=0o600, exist_ok=True)
        args += ["--mount", "type=bind,source=" + str(log) + ",target=/run/startup.log"]
        command = [
            "/bin/sh",
            "-c",
            "exec java -jar /app/app.jar >/run/startup.log 2>&1",
        ]
    container(name, JRE, args, command)
