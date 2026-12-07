import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from artifact import checked_url
from commands import STEPS, TEMP_STEPS, canonical, document
from infrastructure import (
    BUCKET,
    DEPLOY_ROLE,
    STACK,
    STACK_ROLE,
    stack_template,
    pipeline_policy,
    trust_github,
)
import pipeline
import promote


class DeploymentTests(unittest.TestCase):
    def test_only_reviewed_steps_execute_and_diagnostics_are_read_only(self):
        names = set()
        for step in STEPS:
            name, raw = document(step)
            self.assertNotIn(name, names)
            names.add(name)
            self.assertEqual(
                canonical(raw), canonical(json.dumps(json.loads(raw), indent=2))
            )
            script = json.loads(raw)["mainSteps"][0]["inputs"]["runCommand"][0]
            subprocess.run(["bash", "-n"], input=script, text=True, check=True)
            identity = (
                '"$SSM_TempMachine"' if step in TEMP_STEPS else "i-065cce0af77626dcf"
            )
            self.assertIn('test "$(meta instance-id)" = ' + identity, script)
            if step in ("state", "audit"):
                self.assertIn("flock -s", script)
                self.assertNotIn("install -d", script)
            else:
                self.assertLess(script.index("flock -w"), script.index("install -d"))
        with self.assertRaises(ValueError):
            document("shell")

    def test_fixed_template_and_protected_role(self):
        t = stack_template()
        (resource,) = t["Resources"].values()
        p = resource["Properties"]
        self.assertTrue(t["Parameters"]["ActivationCode"]["NoEcho"])
        self.assertEqual(
            (resource["Type"], p["BundleId"], p["Networking"]),
            ("AWS::Lightsail::Instance", "medium_3_0", {"Ports": []}),
        )
        self.assertEqual(p["InstanceName"], "rougether-deploy-green")
        url = (
            "https://"
            + BUCKET
            + ".s3.ap-northeast-2.amazonaws.com/test?versionId=checked"
        )
        policy = pipeline_policy(url, ["reviewed-doc"])["Statement"]
        (create,) = [s for s in policy if s["Action"] == "cloudformation:CreateStack"]
        self.assertIn(STACK, create["Resource"])
        self.assertEqual(
            url, create["Condition"]["StringEquals"]["cloudformation:TemplateUrl"]
        )
        self.assertNotIn("lightsail:CreateInstances", json.dumps(policy))
        self.assertNotIn("UpdateDocument", json.dumps(policy))
        self.assertIn("environment:personal-production", json.dumps(trust_github()))

    def test_artifact_url_and_id(self):
        checked_url("https://a.blob.core.windows.net/result?sig=x")
        for bad in [
            "https://example.com/a",
            "https://a.blob.core.windows.net.example.com",
            "http://a.blob.core.windows.net",
            "https://name@a.blob.core.windows.net",
        ]:
            with self.assertRaises(RuntimeError):
                checked_url(bad)

    def test_prior_slot_names_follow_committed_release(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(promote, "BASE", Path(folder)),
        ):
            r = "1" * 40
            with self.assertRaises(RuntimeError):
                promote.release_slot(r)
            for kind, edge in [
                ("blue-green", "rt-permanent-edge"),
                ("api-releases", "rt-edge-" + r[:16]),
            ]:
                d = Path(folder) / kind / r
                d.mkdir(parents=True)
                (d / "committed").touch()
                self.assertEqual(edge, promote.release_slot(r)["edge"])

    def test_failed_or_still_routed_never_releases_resources(self):
        with (
            patch.object(
                promote,
                "state",
                side_effect=RuntimeError("temporary host still routed"),
            ),
            patch.object(promote, "stop_owned") as stop,
        ):
            with self.assertRaises(RuntimeError):
                promote.release()
            stop.assert_not_called()
