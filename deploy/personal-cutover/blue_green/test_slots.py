import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from commands import document, SOURCE, TEMP, TARGETS

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'runtime'))
import promote
import slot


class ProtocolTest(unittest.TestCase):
    def test_immutable_commands_bind_each_action_to_its_machine_under_lock(self):
        for step,target in TARGETS.items():
            name,raw=document(step)
            self.assertEqual((name,raw),document(step))
            self.assertLess(len(raw.encode()),64000)
            shell=json.loads(raw)['mainSteps'][0]['inputs']['runCommand'][0]
            script=shell.splitlines()
            self.assertIn(f'test "$(meta instance-id)" = {target[1]}',script)
            if step in ('state','audit'):
                self.assertIn('flock -s -w 45 9',script)
                self.assertNotIn('install -d',shell)
                self.assertNotIn('exec 9>',shell)
            else:
                self.assertLess(script.index('flock -w 45 9'),script.index('install -d -m 0700 /run/rougether-green'))
            self.assertNotIn((SOURCE if target==TEMP else TEMP)[1],shell)
            self.assertEqual(subprocess.run(['bash','-n'],input=shell.encode()).returncode,0)
            payload=shell.split("printf '%s' '")[1].split("'")[0]
            with ZipFile(io.BytesIO(base64.b64decode(payload))) as z:
                self.assertEqual(set(z.namelist()),{'admin.css','bug-reports.html','verify_coin.sql','slot.py','promote.py','source_settings.py','handoff.py'})

    def test_temporary_upstreams_authenticate_both_peers_and_permanent_has_no_temporary_dependency(self):
        temp=promote.route(True)
        final=promote.route(False)
        self.assertEqual(temp.count('ssl verify required ca-file /etc/peer.pem crt /etc/slot.pem'),2)
        self.assertNotIn(slot.GREEN,final)
        self.assertNotIn('pem',final)
        self.assertIn('172.29.242.2:8080 check',final)
        self.assertIn('172.29.242.3:8081 check',final)

    def test_admin_probe_supplies_origin_only_to_its_original_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=root/'config/admin-api'
            folder.mkdir(parents=True)
            (folder/'ADMIN_ORIGIN_SECRET').write_text('fixture-origin')
            with patch.multiple(promote,BASE=root,RAM=root),patch.object(promote.http.client,'HTTPConnection') as connect:
                response=connect.return_value.getresponse.return_value
                response.status=302
                response.read.return_value=b''
                self.assertFalse(promote.local_status('127.0.0.1',8081,'/admin/health'))
                connect.return_value.request.assert_called_once_with('GET','/admin/health',headers={'X-Rougether-Admin-Origin':'fixture-origin'})
                self.assertEqual(connect.call_count,1)
                self.assertNotIn('option httpchk',promote.route(False).split('listen admin-api')[1])
                promote.local_status('127.0.0.1',8080,'/api/v1/health')
                connect.return_value.request.assert_called_with('GET','/api/v1/health',headers={})

    def test_origin_rollback_follows_recovery_readiness(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            release='f'*40
            state=root/'blue-green'/release
            state.mkdir(parents=True)
            (state/'promoting').touch()
            ops=[]
            def wait(predicate,seconds,msg):
                ops.append(msg)
                if msg=='recovery readiness':
                    raise RuntimeError('old slot not ready')
            with patch.multiple(promote, BASE=root,RELEASE=release), patch.object(promote,'config'), patch.object(promote,'inspect',return_value={'State':{'Running':False}}), patch.object(promote,'docker',return_value=b'owned'), patch.object(promote,'stop_owned',side_effect=ops.append), patch.object(promote,'wait_for',side_effect=wait):
                with self.assertRaisesRegex(RuntimeError,'old slot not ready'):
                    promote.recover()
            self.assertNotIn(promote.TROUTE,ops)
            self.assertTrue((state/'promoting').exists())

    def test_temporary_app_mounts_only_its_session_and_uses_no_persistent_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            settings=root/'config'
            with patch.object(slot,'digest',return_value=slot.HASHES['user-api.jar']), patch.object(slot,'mount',side_effect=lambda p,t:[str(p),t]),patch.object(slot,'container') as start:
                slot.run_app('user-api',True,root,settings,{'BILLING_COIN_FALLBACK_ENABLED':'true'})
            args=start.call_args.args[2]
            self.assertIn('BILLING_COIN_FALLBACK_ENABLED=true',args)
            self.assertIn(str(settings/'user-api-identity'),args)
            self.assertIn('FURNITURE_LAMBDA_DISPATCH_ENABLED=false',args)
            self.assertEqual(args[args.index('--log-driver')+1],'none')
            self.assertNotIn('/usr/local/bin/aws_signing_helper',args)
