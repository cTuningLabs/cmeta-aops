"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

list-keys - the short way to list the protection keys of this machine (2026-12-12):

    cxt list-keys                             the same as: cxt lock-file --action=keys

It asks the task lock-file to do it, with the console of this run.
"""

from task_c36be4b9314a45e0.api.ctask import InitCTask

LOCK_FILE = 'lock-file,03f2a668e7a44155'


class CTask(InitCTask):
    """The short way to list the protection keys of this machine: lock-file --action=keys."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def run(self,
            ctx: dict,                 # cMeta context
            unparsed = None,
            **more
    ):
        """
        List the protection keys of this machine - the default key first, the default key to lock for when one is
        said, then each key, whether it unlocks here and whom a team's key opens for. The same as lock-file
        --action=keys:

            cxt list-keys
        """
        extra = sorted(k for k in more if k != 'arg2')
        if more.get('arg2') or extra:
            return {'return': 1, 'error': 'cxt list-keys takes no file and no parameter%s (cx protection.key status <key> shows one key)'
                                          % ((': ' + ', '.join('--' + k for k in extra)) if extra else '')}
        control = ctx['control']
        # not verbose: the task's own header was said by this one; lock-file's would only repeat it
        return self.cm.access({'category': self.cmeta['uses_categories']['task'], 'command': 'run', 'arg1': LOCK_FILE,
                               'action': 'keys', 'ctx': ctx, 'verbose': False,
                               'con': control.get('con', False), 'quiet': control.get('quiet', False)})
