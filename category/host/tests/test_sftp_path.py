"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A remote path handed to rclone's sftp: "~" is not expanded there (a folder of that name was made in the home of a
host never probed), a path without a leading / starts at the login's home - so ~/x goes as x.
"""

import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('host_sftp_path_test', Path(__file__).parents[1] / 'api/v1.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SftpPath(unittest.TestCase):
    def setUp(self):
        self.cat = module.Category.__new__(module.Category)

    def test_home_paths_start_at_the_home(self):
        self.assertEqual(self.cat._sftp_path('~/CMETA/repos/x'), 'CMETA/repos/x')
        self.assertEqual(self.cat._sftp_path('~'), '')
        self.assertEqual(self.cat._sftp_path('~//x'), 'x')

    def test_other_paths_are_kept(self):
        for path in ('/home/me/CMETA/repos', 'C:/Users/me/CMETA/repos', 'work/x', '~user/x', 'a/~/b'):
            self.assertEqual(self.cat._sftp_path(path), path)

    def test_the_default_of_a_host_never_probed(self):
        path, source = self.cat._sync_repos_path({'state': {}, 'desc': {}}, {})
        self.assertEqual(source, 'default')
        self.assertFalse(self.cat._sftp_path(path).startswith('~'))


if __name__ == '__main__':
    unittest.main()
