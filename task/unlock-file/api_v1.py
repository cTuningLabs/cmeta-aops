"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

unlock-file - the short way to unlock a locked file (2026-12-11):

    cxt unlock-file <name>.locked             the same as: cxt lock-file <name>.locked --action=unlock
    cxt unlock-file *.locked                  several (a wildcard, or the names one after the other): the
                                              passphrase is asked once for all of them (2026-12-12)

It asks the task lock-file to do it, with the console of this run: the passphrase is asked there, hidden.
"""

from task_c36be4b9314a45e0.api.ctask import InitCTask

LOCK_FILE = 'lock-file,03f2a668e7a44155'


class CTask(InitCTask):
    """The short way to unlock a locked file: lock-file --action=unlock."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def run(self,
            ctx: dict,                 # cMeta context
            target: str = '',          # The locked file (<name>.locked).
            identity: str = '',        # The person's key that opens it (default: who I am on this machine).
            to: str = '',              # The file to make instead of the usual name beside the locked one.
            overwrite: bool = False,   # Replace an output that is there.
            passphrase_file: str = '', # A file whose first line is the passphrase of my key (a test, a script).
            passphrase_env: str = '',  # The environment variable that holds it.
            unparsed = None,
            **more                     # arg3, arg4, ...: further locked files (what a shell makes of a wildcard)
    ):
        """
        Unlock a locked file with my own key - the same as lock-file <file> --action=unlock:

            cxt unlock-file D:\\backups\\my-vm-20261203.tar.zst.locked
            cxt unlock-file D:\\backups\\*.locked
        """
        if not target:
            return {'return': 1, 'error': 'which file? cxt unlock-file <name>.locked'}
        control = ctx['control']
        # not verbose: the task's own header was said by this one; lock-file's would only repeat it (2026-12-12)
        return self.cm.access({'category': self.cmeta['uses_categories']['task'], 'command': 'run', 'arg1': LOCK_FILE,
                               'verbose': False,
                               'target': target, 'action': 'unlock', 'identity': identity, 'to': to,
                               'overwrite': bool(overwrite), 'passphrase_file': passphrase_file,
                               'passphrase_env': passphrase_env, 'ctx': ctx,
                               'con': control.get('con', False), 'quiet': control.get('quiet', False), **more})
