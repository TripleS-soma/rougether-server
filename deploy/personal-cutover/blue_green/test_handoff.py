import base64
import datetime as dt
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from handoff import APP_FILES, BRIDGE_HOST, DB_HOST, export, fingerprint, import_bundle

class HandoffTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.now=dt.datetime.now(dt.timezone.utc)
        self.session={k:'fixture-'+k for k in ('AccessKeyId','SecretAccessKey','SessionToken')}
        self.session.update(Version=1,Expiration=(self.now+dt.timedelta(minutes=59)).isoformat())
        for app,names in APP_FILES.items():
            folder=self.root/app
            folder.mkdir()
            for name in names:
                (folder/name).write_text(DB_HOST+'rougether?sslMode=VERIFY_IDENTITY' if name=='DB_URL' else 'fixture-'+name)
            (folder/'identity.key').write_text('must-never-leave-source')
        self.key=self.root/'key'
        self.cert=self.root/'cert'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-subj','/CN=test',
                        '-days','1','-keyout',str(self.key),'-out',str(self.cert)],check=True,capture_output=True)

    def bundle(self,fp=None):
        return export(self.root,{k:dict(self.session) for k in APP_FILES},'a'*40,self.cert,
                      fp or fingerprint(self.cert),self.now)

    def test_encrypts_only_role_scoped_settings_and_short_sessions(self):
        cipher=self.bundle()
        self.assertNotIn(b'fixture-JWT_SECRET',cipher)
        clear=subprocess.check_output(['openssl','cms','-decrypt','-binary','-inform','DER','-recip',str(self.cert),
                                       '-inkey',str(self.key)],input=cipher)
        data=json.loads(gzip.decompress(clear))
        for app,names in APP_FILES.items():
            files=data['apps'][app]['files']
            self.assertEqual(set(files),names)
            self.assertNotIn('identity.key',files)
            self.assertTrue(base64.b64decode(files['DB_URL']).decode().startswith(BRIDGE_HOST))
        self.assertNotIn('JWT_SECRET',data['apps']['admin-api']['files'])
        self.assertNotIn('ADMIN_ORIGIN_SECRET',data['apps']['user-api']['files'])

    def test_rejects_other_recipient_and_expired_lease(self):
        with self.assertRaises(ValueError): self.bundle('0'*64)
        self.session['Expiration']=self.now.isoformat()
        with self.assertRaises(ValueError): self.bundle()

    def test_rejects_persistent_destination_before_decryption(self):
        cipher=self.bundle()
        destination=self.root/'destination'
        destination.mkdir(mode=0o700)
        with patch('handoff.subprocess.check_output',return_value='ext4\n'), self.assertRaises(ValueError):
            import_bundle(cipher,hashlib.sha256(cipher).hexdigest(),self.cert,self.key,destination,'a'*40,self.now)
