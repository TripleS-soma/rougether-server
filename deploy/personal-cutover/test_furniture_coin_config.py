"""Verify effective live Compose flags offline, including the original cutover snapshot."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from runtime.source_settings import render


RUNTIME = Path(__file__).resolve().parent / "runtime"
KEY = "BILLING_COIN_FALLBACK_ENABLED"


class FurnitureCoinConfigTest(unittest.TestCase):
    def test_live_user_api_coin_payment(self):
        for source_value, expected in [(None, "true"), ("true", "true"), ("false", "false")]:
            with self.subTest(source_value=source_value), tempfile.TemporaryDirectory() as tmp:
                flags = Path(tmp) / "user-settings.env"
                data = {"sourceAccount": "776158585524", "region": "ap-northeast-2",
                        "run": "123", "release": "a" * 40,
                        "userApiSettings": {} if source_value is None else {KEY: source_value}}
                render(base64.b64encode(json.dumps(data).encode()), flags)
                env = dict(os.environ, RELEASE_FLAGS=str(flags), RUNTIME_CONFIG=tmp, RUNTIME_JARS=tmp,
                           DB_ROOT_CNF=tmp + "/root.cnf", DB_RELEASE_DATA=tmp, DB_RELEASE_CONFIG=tmp,
                           DB_COLLATION="utf8mb4_0900_ai_ci", RELEASE_ROUTING=tmp)
                env.pop(KEY, None)
                cmd = ["docker", "compose", "--env-file", str(flags), "--profile", "writer"]
                for overlay in ("apps", "identity", "database", "routing", "live"):
                    cmd.extend(["-f", str(RUNTIME / f"compose.{overlay}.yaml")])
                result = subprocess.check_output(cmd + ["config", "--format", "json"], env=env)
                services = json.loads(result)["services"]
                self.assertEqual(expected, services["user-api"]["environment"][KEY])
                for name in ("admin-api", "batch"):
                    self.assertNotIn(KEY, services[name]["environment"])


if __name__ == "__main__":
    unittest.main()
