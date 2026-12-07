"""CI가 검증한 두 실행 JAR를 현재 릴리스 디렉터리에 원자적으로 설치한다."""

import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import tempfile
import urllib.parse
import zipfile

from slot import BASE, CSS, HASHES, JARS, RAM, RELEASE, digest, require, run


def locator(token, repository, artifact_id):
    if repository != "TripleS-soma/rougether-server" or not str(artifact_id).isdigit():
        raise ValueError("untrusted artifact identity")
    conn = http.client.HTTPSConnection("api.github.com", timeout=10)
    try:
        conn.request(
            "GET",
            f"/repos/{repository}/actions/artifacts/{artifact_id}/zip",
            headers={
                "Authorization": "Bearer " + token,
                "User-Agent": "rougether-production-cd",
            },
        )
        reply = conn.getresponse()
        require(reply.status in (302, 307), "artifact redirect not available")
        url = reply.getheader("Location")
        checked_url(url)
        return url
    finally:
        conn.close()


def checked_url(url):
    p = urllib.parse.urlsplit(url)
    require(
        p.scheme == "https"
        and p.hostname
        and p.hostname.endswith((".blob.core.windows.net", ".githubusercontent.com"))
        and not p.username
        and not p.password
        and p.port in (None, 443)
        and not p.fragment,
        "unrecognized GitHub artifact storage",
    )
    return p


def receive():
    if JARS.exists():
        require(
            all(digest(JARS / name) == sha for name, sha in HASHES.items()),
            "existing artifact changed",
        )
        return {"jarsVerified": True}
    url = run(
        "openssl",
        "cms",
        "-decrypt",
        "-inform",
        "DER",
        "-binary",
        "-recip",
        RAM / "cert.pem",
        "-inkey",
        RAM / "key.pem",
        data=base64.b64decode(os.environ["SSM_Locator"], validate=True),
    ).decode()
    p = checked_url(url)
    JARS.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(
        shutil.disk_usage(JARS.parent).free > 2 * 1024**3,
        "insufficient space for release artifacts",
    )
    with tempfile.TemporaryDirectory(dir=JARS.parent) as name:
        tmp = Path(name)
        conn = http.client.HTTPSConnection(p.hostname, timeout=30)
        try:
            conn.request("GET", p.path + ("?" + p.query if p.query else ""))
            r = conn.getresponse()
            require(r.status == 200, "artifact download failed")
            with (tmp / "archive").open("xb") as out:
                while chunk := r.read(1024 * 1024):
                    require(
                        out.tell() + len(chunk) <= 650 * 1024**2,
                        "artifact exceeds size limit",
                    )
                    out.write(chunk)
        finally:
            conn.close()
        require(
            digest(tmp / "archive") == os.environ["SSM_ArchiveSha"],
            "artifact checksum mismatch",
        )
        dest = tmp / "jars"
        dest.mkdir()
        with zipfile.ZipFile(tmp / "archive") as z:
            require(
                sorted(z.namelist()) == sorted(HASHES), "unexpected archive members"
            )
            for n, sha in HASHES.items():
                require(
                    0 < z.getinfo(n).file_size < 350 * 1024**2,
                    "unexpected application size",
                )
                with z.open(n) as src, (dest / n).open("xb") as out:
                    shutil.copyfileobj(src, out)
                require(digest(dest / n) == sha, "application digest mismatch")
        with zipfile.ZipFile(dest / "admin-api.jar") as z:
            require(
                hashlib.sha256(
                    z.read("BOOT-INF/classes/static/css/admin.css")
                ).hexdigest()
                == CSS,
                "admin CSS manifest mismatch",
            )
        os.rename(dest, JARS)
    return {"jarsVerified": True}
