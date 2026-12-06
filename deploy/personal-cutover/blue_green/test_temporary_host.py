import unittest
from unittest.mock import Mock

from botocore.exceptions import ClientError
from temporary_host import ACCOUNT, PRIMARY, REGION, ROLE, TAGS, TEMP, check_instance, prepare, tags

RELEASE = 'a'*40


class TemporaryHostTest(unittest.TestCase):
    def setUp(self):
        self.ls = Mock()
        self.ssm = Mock()
        sts = Mock()
        sts.get_caller_identity.return_value = {'Account': ACCOUNT}
        self.session = Mock()
        self.session.client.side_effect = {'lightsail': self.ls, 'ssm': self.ssm, 'sts': sts}.__getitem__
        self.host = dict(name=TEMP, bundleId='medium_3_0', state={'name':'running'},
                         tags=tags({**TAGS, 'Release': RELEASE, 'Activation':'test-activation'}),
                         privateIpAddress='172.26.10.15', location={'availabilityZone': REGION+'a'},
                         supportCode='account/i-'+'1'*17)
        self.primary = {'privateIpAddress':'172.26.10.189', 'state':{'name':'running'}}
        self.ls.get_instance_port_states.return_value = {'portStates':[]}
        self.ssm.describe_instance_information.return_value = {'InstanceInformationList': [
            {'PingStatus':'Online','IPAddress':self.host['privateIpAddress'],'IamRole':ROLE,'InstanceId':'mi-'+'a'*17}]}
        self.notfound = ClientError({'Error':{'Code':'NotFoundException'}},'GetInstance')

    def test_first_launch_and_idempotent_retry(self):
        self.ls.get_instance.side_effect = [{'instance':self.primary},self.notfound,{'instance':self.host}]
        self.ssm.create_activation.return_value={'ActivationId':'test-activation','ActivationCode':'test-code'}
        receipt = prepare(self.session,RELEASE,Mock())
        self.assertEqual(receipt['instance'],TEMP)
        create=self.ls.create_instances.call_args.kwargs
        self.assertEqual(create['instanceNames'],[TEMP])
        self.assertEqual(create['bundleId'],'medium_3_0')
        self.assertNotIn('test-code',str(receipt))
        self.ls.get_instance.side_effect=[{'instance':self.primary},{'instance':self.host},{'instance':self.host}]
        self.assertEqual(prepare(self.session,RELEASE,Mock()),receipt)
        self.ls.create_instances.assert_called_once()

    def test_other_release_and_wrong_node_are_rejected(self):
        with self.assertRaises(RuntimeError):
            check_instance(dict(self.host,name=PRIMARY),RELEASE)
        with self.assertRaises(RuntimeError):
            check_instance(self.host,'b'*40)
        self.ls.get_instance.side_effect=[{'instance':self.primary},{'instance':self.host},{'instance':self.host}]
        self.ssm.describe_instance_information.return_value['InstanceInformationList'][0]['IPAddress']='172.26.10.189'
        with self.assertRaises(RuntimeError):
            prepare(self.session,RELEASE,Mock())

    def test_public_ingress_fails_before_receipt(self):
        self.ls.get_instance.side_effect=[{'instance':self.primary},{'instance':self.host},{'instance':self.host}]
        self.ls.get_instance_port_states.return_value={'portStates':[{'state':'open'}]}
        with self.assertRaises(RuntimeError):
            prepare(self.session,RELEASE,Mock())
        self.ssm.describe_instance_information.assert_not_called()
