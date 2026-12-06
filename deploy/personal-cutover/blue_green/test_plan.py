import unittest
from plan import ADMIN_BLUE, USER_BLUE, check, db_config, route_config


def fixture():
    return {'migration94': True, 'availableMemoryBytes': 4 * 1024**3,
            'clientAddresses': ['172.29.242.2/28', '172.29.242.3/28'],
            'services': {'user-api': {'jarSha256': USER_BLUE, 'memoryLimit': 1280 * 1024**2, 'coinFallback': 'unset'},
                         'admin-api': {'jarSha256': ADMIN_BLUE, 'memoryLimit': 768 * 1024**2}}}


class PlanTest(unittest.TestCase):
    def test_accepts_expected_blue(self):
        check(fixture())
        self.assertIn('reject if !{ src 172.29.242.8 172.29.242.9 }', db_config())
        self.assertIn('bind 172.26.10.189:13306', db_config())
        self.assertEqual(route_config('e' * 40).count('http-check expect status 200'), 2)

    def test_blocks_drift_and_unavailable_slots(self):
        for change in [{'availableMemoryBytes': 128 * 1024**2}, {'clientAddresses': ['172.29.242.8/28']},
                       {'migration94': False}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                check({**fixture(), **change})
        sample = fixture()
        sample['services']['user-api']['coinFallback'] = 'false'
        with self.assertRaises(ValueError):
            check(sample)


if __name__ == '__main__':
    unittest.main()
