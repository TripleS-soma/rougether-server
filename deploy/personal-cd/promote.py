"""트래픽 전환과 복귀. 재시작 가능한 기존 슬롯은 복귀를 확인할 때까지 보존한다."""

import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import handoff
from source_settings import validated
from slot import (
    APPS,
    BASE,
    CSS,
    GREEN,
    HAP,
    HASHES,
    JARS,
    JRE,
    NET,
    ORIGIN,
    RAM,
    RELEASE,
    config,
    digest,
    docker,
    flags,
    haproxy,
    inspect,
    local_cert,
    now,
    peer,
    pull,
    require,
    run,
    run_app,
    sessions,
    transfer_server,
)

DB = "rt-transient-db"
TROUTE = "rt-transient-edge"
FROUTE = "rt-edge-" + RELEASE[:16]
COIN_SQL = None
ENDPOINTS = {
    "user-api": "https://43.203.93.12/api/v1/health",
    "admin-api": "https://43.203.93.12:8443/login",
}
DEFAULTS = "global\n  maxconn 2048\ndefaults\n  mode http\n  timeout connect 3s\n  timeout client 60s\n  timeout server 60s\n  timeout tunnel 1h\n"


def route(temp):
    label = ("temporary-" if temp else "final-") + RELEASE
    cfg = DEFAULTS
    for i, (app, (port, health)) in enumerate(APPS.items()):
        target = (
            f"{GREEN}:{18443 + i} ssl verify required ca-file /etc/peer.pem crt /etc/slot.pem"
            if temp
            else f"172.29.242.{2 + i}:{port}"
        )
        # The admin listener rejects all unauthenticated bridge requests. Its full
        # authenticated health is checked separately before routing either gateway.
        check = (
            "  option tcp-check\n"
            if app == "admin-api"
            else f"  option httpchk GET {health}\n  http-check expect status 200\n"
        )
        cfg += f"listen {app}\n  bind :{port}\n{check}  http-response set-header X-Rougether-Slot {label}\n  server active {target} check inter 2s\n"
    return cfg


def internal_response(host, port, path):
    # Never forward this header through a redirect, environment proxy, or command argument.
    headers = {}
    if port == 8081:
        folder = config() if (BASE / "serving/selection").is_file() else RAM / "config"
        headers["X-Rougether-Admin-Origin"] = (
            (folder / "admin-api/ADMIN_ORIGIN_SECRET").read_text().strip()
        )
    connection = http.client.HTTPConnection(host, port, timeout=4)
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        return response.status, response.read(200000)
    finally:
        connection.close()


def local_status(host, port, path):
    return internal_response(host, port, path)[0] == 200


def wait_for(test, seconds, msg):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if test():
                return
        except (RuntimeError, OSError):
            pass
        time.sleep(2)
    raise RuntimeError(msg)


def public(slot):
    for url in ENDPOINTS.values():
        req = urllib.request.Request(
            url + "?slotprobe=" + str(time.time_ns()),
            headers={"Cache-Control": "no-cache"},
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            if r.status != 200 or r.headers.get("X-Rougether-Slot", "") != slot:
                return False
    return True


def stop_owned(name):
    ids = docker("ps", "-aq", "--filter", "name=^/" + name + "$").strip()
    if ids:
        require(
            inspect(name)["Config"]["Labels"].get("rougether.rollout") == RELEASE,
            "different rollout owns " + name,
        )
        docker("rm", "-f", name)


def setup():
    result = local_cert(GREEN)
    require(
        run("findmnt", "-no", "FSTYPE", "-T", RAM).strip() == b"tmpfs"
        and not Path("/proc/swaps").read_text().splitlines()[1:],
        "temporary host storage",
    )
    docker("pull", HAP, timeout=160)
    return {"peer": result}


def prepare():
    cf = config()
    prior = active()
    require(
        prior["revision"] != RELEASE and public("final-" + prior["revision"]),
        "previous public release",
    )
    for app, name in prior["apps"].items():
        data = inspect(name)
        require(
            data["State"]["Running"]
            and data["Config"]["Labels"].get("rougether.rollout") == prior["revision"],
            "previous slot identity",
        )
    for name, sha in HASHES.items():
        require(digest(JARS / name) == sha, "release artifact mismatch")
    schema_compatible(JARS / "user-api.jar", prior["apps"]["user-api"])
    # No export or proxy replacement while a previous transition is carrying traffic.
    require(
        not docker("ps", "-q", "--filter", "name=^/" + TROUTE + "$").strip(),
        "temporary route already active",
    )
    if (
        subprocess.run(
            ["systemctl", "is-active", "--quiet", "rt-green-artifacts.service"]
        ).returncode
        == 0
    ):
        run("systemctl", "stop", "rt-green-artifacts.service")
    cert = peer()
    own = local_cert(ORIGIN)
    cipher = handoff.export(
        cf, sessions(), RELEASE, cert, handoff.fingerprint(cert), now()
    )
    (RAM / "settings.cms").write_bytes(cipher)
    (RAM / "flags.json").write_text(json.dumps(flags()))
    cfg = (
        DEFAULTS.replace("mode http", "mode tcp")
        + f"listen db\n  bind {ORIGIN}:13306\n  tcp-request connection reject if !{{ src {GREEN} }}\n  server database 172.29.243.2:3306\n"
    )
    stop_owned(DB)
    haproxy(DB, RAM, cfg, "host")
    env = [
        "--setenv=" + k + "=" + os.environ[k]
        for k in (
            "SSM_Release",
            "SSM_TempIp",
            "SSM_UserSha",
            "SSM_AdminSha",
            "SSM_CssSha",
        )
    ]
    run(
        "systemd-run",
        "--quiet",
        "--collect",
        *env,
        "--unit=rt-green-artifacts",
        "--property=RuntimeMaxSec=900",
        "--property=LimitCORE=0",
        "--property=StandardOutput=null",
        "--property=StandardError=null",
        "/usr/bin/python3",
        "-B",
        str(Path(__file__).resolve()),
        "serve",
    )
    return {"peer": own, "sha": hashlib.sha256(cipher).hexdigest()}


def startup_stage(path):
    # 원문, 예외 메시지 및 설정값은 임시 서버 밖으로 전송하지 않는다.
    with path.open("rb") as source:
        source.seek(max(0, path.stat().st_size - 65536))
        tail = source.read()
    for marker, stage in (
        (b"OutOfMemoryError", "memory"),
        (b"SSLHandshakeException", "tls"),
        (b"Access denied for user", "db-auth"),
        (b"Communications link failure", "db-connect"),
        (b"Connection refused", "refused"),
        (b"SocketTimeoutException", "timeout"),
        (b"Could not resolve placeholder", "config"),
        (b"APPLICATION FAILED TO START", "failed"),
        (b"Tomcat started", "listening"),
        (b"Initialized JPA", "jpa"),
        (b"Start completed", "pool"),
        (b"HikariPool", "database"),
        (b"Tomcat initialized", "context"),
    ):
        if marker in tail:
            return stage
    return "starting" if tail else "empty"


def warm():
    peer()
    for name, sha in HASHES.items():
        p = RAM / name
        if not p.exists() or digest(p) != sha:
            pull(name, p)
        require(digest(p) == sha, "candidate JAR digest")
    pull("settings.cms", RAM / "settings.cms")
    pull("flags.json", RAM / "flags.json")
    env = json.loads((RAM / "flags.json").read_text())
    require(
        validated(env) == env and env.get("BILLING_COIN_FALLBACK_ENABLED") == "true",
        "candidate feature flags",
    )
    # A prior attempt can only be replaced before any traffic can arrive.
    if docker("ps", "-q", "--filter", "name=^/rt-temp-tls$").strip():
        # prepare() has verified the original public route and absence of its temp proxy.
        stop_owned("rt-temp-tls")
    for app in APPS:
        stop_owned("rt-temp-" + app)
    dst = RAM / "config"
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(mode=0o700)
    handoff.import_bundle(
        (RAM / "settings.cms").read_bytes(),
        os.environ["SSM_Digest"],
        RAM / "cert.pem",
        RAM / "key.pem",
        dst,
        RELEASE,
        now(),
    )
    cfg = DEFAULTS
    for i, (app, (port, path)) in enumerate(APPS.items()):
        run_app(app, True, RAM, dst, env)
        cfg += f"listen {app}\n  bind {GREEN}:{18443 + i} ssl crt /etc/slot.pem verify required ca-file /etc/peer.pem\n  tcp-request connection reject if !{{ src {ORIGIN} }}\n  server app 127.0.0.1:{port} check\n"
    try:
        wait_for(
            lambda: all(local_status("127.0.0.1", p, h) for p, h in APPS.values()),
            480,
            "temporary JVM readiness",
        )
    except RuntimeError:
        info = []
        for app, (port, path) in APPS.items():
            try:
                code = internal_response("127.0.0.1", port, path)[0]
            except (OSError, http.client.HTTPException):
                code = 0
            st = inspect("rt-temp-" + app)["State"]
            stage = startup_stage(RAM / (app + ".startup"))
            info.append(
                f"{app} {code} {stage} run {st['Running']} x {st['ExitCode']} oom {st['OOMKilled']}"
            )
        raise RuntimeError("temporary readiness " + ", ".join(info))
    code, body = internal_response("127.0.0.1", 8081, "/css/admin.css")
    require(
        code == 200 and hashlib.sha256(body).hexdigest() == CSS,
        "temporary admin layout",
    )
    stop_owned("rt-temp-tls")
    haproxy("rt-temp-tls", RAM, cfg, "host", tls=True)
    return {"temporaryAppsReady": True}


def attach_route(name, root, temp):
    haproxy(name, root, route(temp), "bridge", tls=temp, restart=not temp)
    # Independent upstream checks must pass before advertising the canonical names.
    if temp:
        ip = inspect(name)["NetworkSettings"]["Networks"]["bridge"]["IPAddress"]
        wait_for(
            lambda: all(local_status(ip, p, h) for p, h in APPS.values()),
            30,
            "temporary TLS route readiness",
        )
    docker(
        "network",
        "connect",
        "--alias",
        "user-api",
        "--alias",
        "admin-api",
        "--ip",
        "172.29.242." + ("10" if temp else "11"),
        NET,
        name,
    )


def verify_final():
    results = {}
    for app, (p, h) in APPS.items():
        info = inspect(app_names(RELEASE)[app])
        require(
            info["State"]["Running"]
            and info["Config"]["Image"] == JRE
            and info["Config"]["Labels"].get("rougether.rollout") == RELEASE,
            "final image or state",
        )
        require(
            local_status(info["NetworkSettings"]["Networks"][NET]["IPAddress"], p, h),
            "final health",
        )
        jar = next(m for m in info["Mounts"] if m["Destination"] == "/app/app.jar")
        require(
            not jar["RW"] and digest(Path(jar["Source"])) == HASHES[app + ".jar"],
            "final JAR",
        )
        if app == "user-api":
            require(
                "BILLING_COIN_FALLBACK_ENABLED=true" in info["Config"]["Env"],
                "final coin payment flag",
            )
        results[app] = {
            "jar": HASHES[app + ".jar"],
            "image": info["Image"],
            "health": 200,
        }
    wait_for(lambda: public("final-" + RELEASE), 35, "public final origin")
    require(
        hashlib.sha256(
            run(
                "curl",
                "-fsS",
                "--max-time",
                "6",
                "https://43.203.93.12:8443/css/admin.css",
            )
        ).hexdigest()
        == CSS,
        "public admin CSS",
    )
    return results


def app_names(revision):
    return {app: "rt-live-" + revision[:16] + "-" + app for app in APPS}


def release_slot(revision):
    require(re.fullmatch("[0-9a-f]{40}", revision), "invalid active release")
    if (BASE / "api-releases" / revision / "committed").exists():
        return {
            "revision": revision,
            "apps": app_names(revision),
            "edge": "rt-edge-" + revision[:16],
        }
    require(
        (BASE / "blue-green" / revision / "committed").is_file(),
        "initial production release not committed",
    )
    return {
        "revision": revision,
        "apps": {app: "rt-final-" + app for app in APPS},
        "edge": "rt-permanent-edge",
    }


def active():
    return release_slot((BASE / "serving/blue-green-live").read_text().strip())


def schema_compatible(candidate, active_user):
    # Flyway is run separately in production. Compare the migration bytes built into both domain JARs.
    import io
    import zipfile

    def migrations(jar):
        with zipfile.ZipFile(jar) as outer:
            (module,) = [
                n
                for n in outer.namelist()
                if re.fullmatch(r"BOOT-INF/lib/domain(?:-[^/]+)?\.jar", n)
            ]
            with zipfile.ZipFile(io.BytesIO(outer.read(module))) as inner:
                entries = {
                    n: hashlib.sha256(inner.read(n)).digest()
                    for n in inner.namelist()
                    if n.startswith("db/migration/") and n.endswith(".sql")
                }
                require(bool(entries), "migration history missing")
                return entries

    (mount,) = [
        m
        for m in inspect(active_user)["Mounts"]
        if m["Destination"] == "/app/app.jar" and not m["RW"]
    ]
    require(
        migrations(candidate) == migrations(mount["Source"]),
        "database migration requires separate rollout",
    )


def previous(root):
    revision = (root / "previous").read_text().strip()
    require(
        re.fullmatch("[0-9a-f]{40}", revision) and revision != RELEASE,
        "invalid rollback revision",
    )
    prior = active()
    require(prior["revision"] == revision, "rollback target changed")
    return prior


def recover():
    root = JARS.parent
    inflight = BASE / "serving/cd-inflight"
    if not inflight.exists() or inflight.read_text().strip() != RELEASE:
        return {"recoveryNeeded": False}
    if (BASE / "serving/blue-green-live").read_text().strip() == RELEASE:
        verify_final()
        (root / "committed").touch()
        inflight.unlink()
        return {"recoveryNeeded": False}
    prior = previous(root)
    if (
        not inspect(prior["edge"])["State"]["Running"]
        and not docker("ps", "-q", "--filter", "name=^/" + TROUTE + "$").strip()
    ):
        attach_route(TROUTE, RAM, True)
    stop_owned(FROUTE)
    for name in app_names(RELEASE).values():
        stop_owned(name)
    for name in prior["apps"].values():
        if not inspect(name)["State"]["Running"]:
            docker("start", name)
    wait_for(
        lambda: all(
            local_status("172.29.242." + str(2 + i), p, h)
            for i, (p, h) in enumerate(APPS.values())
        ),
        200,
        "previous JVM recovery",
    )
    if not inspect(prior["edge"])["State"]["Running"]:
        docker("start", prior["edge"])
    wait_for(
        lambda: all(local_status("172.29.242.11", p, h) for p, h in APPS.values()),
        40,
        "previous proxy recovery",
    )
    stop_owned(TROUTE)
    wait_for(
        lambda: public("final-" + prior["revision"]),
        40,
        "previous public origin recovery",
    )
    inflight.unlink()
    return {"previousRestored": True}


def state():
    config()
    prior = active()
    inflight = BASE / "serving/cd-inflight"
    require(not inflight.exists(), "active transition requires recovery")
    require(
        not docker("ps", "-q", "--filter", "name=^/" + TROUTE + "$").strip(),
        "temporary host still routed",
    )
    wait_for(
        lambda: public("final-" + prior["revision"]), 30, "unexpected public origin"
    )
    return {
        "phase": "committed" if prior["revision"] == RELEASE else "previous",
        "active": prior["revision"],
    }


def promote():
    root = JARS.parent
    if state()["phase"] == "committed":
        return verify_final()
    prior = active()
    for name in [prior["edge"], *prior["apps"].values()]:
        data = inspect(name)
        require(
            data["State"]["Running"]
            and data["Config"]["Labels"].get("rougether.rollout") == prior["revision"],
            "live container identity",
        )
    require(
        not any(
            docker("ps", "-aq", "--filter", "name=^/" + n + "$").strip()
            for n in [FROUTE, TROUTE, *app_names(RELEASE).values()]
        ),
        "candidate name occupied",
    )
    (root / "previous").write_text(prior["revision"])
    inflight = BASE / "serving/cd-inflight"
    with inflight.open("x") as f:
        f.write(RELEASE)
    try:
        env = [
            "--setenv=" + k + "=" + os.environ[k]
            for k in (
                "SSM_Release",
                "SSM_UserSha",
                "SSM_AdminSha",
                "SSM_CssSha",
                "SSM_TempIp",
            )
        ]
        run(
            "systemd-run",
            "--quiet",
            "--collect",
            "--on-active=13min",
            "--unit=rt-cd-recover-" + str(time.time_ns()),
            *env,
            "/usr/bin/flock",
            "-w",
            "180",
            "/run/rougether-deploy.lock",
            "/usr/bin/python3",
            "-B",
            str(Path(__file__).resolve()),
            "recover",
        )
        attach_route(TROUTE, RAM, True)
        (root / "opened-at").write_text(now().strftime("%Y-%m-%d %H:%M:%S"))
        docker("stop", "--time", "20", prior["edge"])
        wait_for(lambda: public("temporary-" + RELEASE), 35, "temporary public route")
        for name in prior["apps"].values():
            docker("stop", "--time", "30", name)
        for app in APPS:
            run_app(app, False, root, config(), flags())
        wait_for(
            lambda: all(
                local_status("172.29.242." + str(2 + i), p, h)
                for i, (p, h) in enumerate(APPS.values())
            ),
            220,
            "permanent JVM readiness",
        )
        attach_route(FROUTE, root, False)
        wait_for(
            lambda: all(local_status("172.29.242.11", p, h) for p, h in APPS.values()),
            35,
            "permanent proxy readiness",
        )
        stop_owned(TROUTE)
        result = verify_final()
        pointer = BASE / "serving/blue-green-live"
        tmp = pointer.with_suffix(".pending")
        tmp.write_text(RELEASE + "\n")
        os.replace(tmp, pointer)
        (root / "committed").touch()
        inflight.unlink()
        return result
    except Exception:
        recover()
        raise


def coin_counts(timestamp):
    require(
        re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:]{8}", timestamp),
        "cutover timestamp",
    )
    proof = COIN_SQL or Path(__file__).with_name("verify_coin.sql").read_text()
    sql = ("SET @opened_at='" + timestamp + "';\n" + proof).encode()
    return json.loads(
        docker(
            "exec",
            "-i",
            "rougether-release-mysql-1",
            "mysql",
            "--defaults-extra-file=/run/release-root.cnf",
            "-N",
            "-B",
            "rougether",
            data=sql,
        )
    )


def audit():
    root = JARS.parent
    require((root / "committed").exists(), "release has not committed")
    services = verify_final()
    timestamp = (root / "opened-at").read_text()
    coin = coin_counts(timestamp)
    errors = {}
    prior = release_slot((root / "previous").read_text().strip())
    for name in (
        *prior["apps"].values(),
        *app_names(RELEASE).values(),
        "rougether-release-batch-1",
    ):
        result = subprocess.run(
            ["docker", "logs", "--since", "1h", name],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        require(result.returncode == 0, "application log unavailable")
        errors[name] = sum(
            bool(re.search(rb"\b(ERROR|FATAL)\b", line))
            for line in result.stdout.splitlines()
        )
    return dict(
        services=services, coin=coin, errorsLastHour=errors, openedAtUtc=timestamp
    )


def scrub():
    for name in ["rt-temp-tls", *("rt-temp-" + a for a in APPS)]:
        stop_owned(name)
    if (RAM / "config").exists():
        shutil.rmtree(RAM / "config")
    for name in (
        "settings.cms",
        "key.pem",
        "tls.pem",
        "flags.json",
        "peer.pem",
        "cert.pem",
    ):
        (RAM / name).unlink(missing_ok=True)
    for app in APPS:
        (RAM / (app + ".startup")).unlink(missing_ok=True)
    return {"temporarySettingsRemoved": True}


def prune_older_slots():
    # Keep the live revision and its immediate predecessor, including all recovery material.
    primary = active()
    if primary["revision"] != RELEASE:
        return
    parent = JARS.parent.parent
    keep = {RELEASE, (JARS.parent / "previous").read_text().strip()}
    for root in parent.iterdir():
        revision = root.name
        if (
            root.is_symlink()
            or not re.fullmatch("[0-9a-f]{40}", revision)
            or revision in keep
            or not (root / "committed").is_file()
        ):
            continue
        names = [*app_names(revision).values(), "rt-edge-" + revision[:16]]
        removable = []
        for name in names:
            if not docker("ps", "-aq", "--filter", "name=^/" + name + "$").strip():
                continue
            data = inspect(name)
            require(
                not data["State"]["Running"]
                and data["Config"]["Labels"].get("rougether.rollout") == revision,
                "old slot still active or unexpected",
            )
            removable.append(name)
        for name in removable:
            docker("rm", name)
        shutil.rmtree(root)


def release():
    state()
    require(
        not docker("ps", "-aq", "--filter", "name=^/" + TROUTE + "$").strip(),
        "temporary route remains",
    )
    stop_owned(DB)
    # The file server has a 15-minute hard timeout and may already have exited.
    if (
        subprocess.run(
            ["systemctl", "is-active", "--quiet", "rt-green-artifacts.service"]
        ).returncode
        == 0
    ):
        run("systemctl", "stop", "rt-green-artifacts.service")
    for name in (
        "settings.cms",
        "key.pem",
        "tls.pem",
        "flags.json",
        "peer.pem",
        "cert.pem",
    ):
        (RAM / name).unlink(missing_ok=True)
    prune_older_slots()
    return {"permanentRouteVerified": True, "temporaryDbListenerRemoved": True}


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "serve":
        transfer_server()
    else:
        require(re.fullmatch("[a-f0-9]{40}", RELEASE), "invalid release")
        from artifact import receive

        funcs = {
            "key": lambda: {"peer": local_cert(ORIGIN)},
            "receive": receive,
            "setup": setup,
            "prepare": prepare,
            "warm": warm,
            "promote": promote,
            "audit": audit,
            "release": release,
            "recover": recover,
            "state": state,
            "scrub": scrub,
        }
        print(json.dumps(funcs[sys.argv[1]]()))
