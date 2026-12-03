"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

lock-file - a file or a folder locked for the holders of a key, and unlocked again. For backups first: an archive
or a backup folder that lies on a drive or travels with a sync is read by nobody but the persons it was locked for.

    cx task run lock-file --action=keys                      the keys something can be locked for on this machine
    cx task run lock-file <file or folder> --key=<key>       lock it: <name>.locked beside it; the plain one goes
                                                             after the locked file was read back whole
    cx task run lock-file <name>.locked --action=status      what it holds, for whom, whether a key here opens it
    cx task run lock-file <name>.locked --action=unlock      unlock it with my own key (its passphrase is asked)

Locking asks nothing: no passphrase is needed to lock. The form of a locked file and what is asked of cMeta are in
src/cmeta_lock_file.py; _desc.yaml has the parameters. cMeta 0.46 or newer (the categories protection and
protection.key).
"""

import os
import sys

from task_c36be4b9314a45e0.api.ctask import InitCTask

ACTIONS = ('lock', 'unlock', 'status', 'keys')


def _core():
    """The module beside this file (its own name, so that no other task's module is taken for it)."""
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'src')
    if src not in sys.path:
        sys.path.insert(0, src)
    import cmeta_lock_file
    return cmeta_lock_file


class CTask(InitCTask):
    """A file or a folder locked for the holders of a key, and unlocked again."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def run(self,
            ctx: dict,                 # cMeta context
            target: str = '',          # The file or folder to lock; the locked file to unlock or to look at.
            action: str = '',          # lock (default for a plain file or folder) | unlock | status (default for a locked file) | keys
            key: str = '',             # lock: the key it is locked for - a person's, or a team's (then every holder opens it).
            identity: str = '',        # unlock: the person's key that opens it (default: who I am on this machine).
            to: str = '',              # The file to make instead of the usual name beside the source.
            keep: bool = False,        # lock: leave the plain file or folder where it is.
            overwrite: bool = False,   # Replace an output that is there.
            passphrase_file: str = '', # unlock: a file whose first line is the passphrase of my key (a test, a script).
            passphrase_env: str = '',  # unlock: the environment variable that holds it.
            unparsed = None,
    ):
        """
        Lock a file or a folder for the holders of a key, look at a locked file, or unlock it:

            cx task run lock-file --action=keys
            cx task run lock-file D:\\backups\\my-vm-20261203.tar.zst --key=my-team-key
            cx task run lock-file D:\\backups\\my-vm-20261203.tar.zst.locked
            cx task run lock-file D:\\backups\\my-vm-20261203.tar.zst.locked --action=unlock
        """
        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        L = _core()

        def say(text):
            if con:
                print('cMeta info: %s' % text, flush = True)

        action = str(action or '').strip().lower()
        if not action:
            action = 'keys' if not target else ('status' if str(target).lower().endswith(L.EXTENSION) else 'lock')
        if action not in ACTIONS:
            return {'return': 1, 'error': 'the action "%s" is not one of %s' % (action, ', '.join(ACTIONS))}

        try:
            if action == 'keys':
                rows, me = L.Engine(self.cm).keys()
                keys = []
                for k in rows:
                    if k.get('kind') == 'person':
                        keys.append({'name': k['name'], 'kind': 'person', 'who': k.get('who') or '', 'opens_for': [k['name']] if k.get('public') else [],
                                     'private_here': str(k.get('private')).startswith(('sealed by', 'a plain file'))})
                    elif k.get('kind') == 'team':
                        _, there, missing = L.holders_of(rows, k['name'])
                        keys.append({'name': k['name'], 'kind': 'team', 'who': k.get('team') or '', 'opens_for': [h['name'] for h in there],
                                     'not_here': missing})
                if con:
                    print('cMeta info: I am %s' % (me or 'nobody yet on this machine (cx protection.key identity <person key>)'))
                    if not keys:
                        print('cMeta info: no key on this machine: cx protection.key person <repository>:<name> makes one')
                    for k in keys:
                        print('cMeta info: %-6s  %s%s' % (k['kind'], k['name'], ('  - ' + k['who']) if k['who'] else ''))
                        if k['kind'] == 'team':
                            print('cMeta info:           a file locked for it opens for: %s%s' % (
                                ', '.join(k['opens_for']) or 'nobody here', ('; NOT for (their public half is not on this machine): ' + ', '.join(k['not_here'])) if k['not_here'] else ''))
                        else:
                            print('cMeta info:           %s' % ('its private half is here: it unlocks on this machine' if k['private_here']
                                                              else 'the public half only: a file can be locked for it here, and unlocked where its private half is'))
                return {'return': 0, 'identity': me, 'keys': keys}

            if not target:
                return {'return': 1, 'error': 'which file? cx task run lock-file <file or folder> --key=<key>'}

            if action == 'status':
                d = L.describe(self.cm, target)
                if con:
                    c = d['content']
                    print('cMeta info: %s' % d['file'])
                    inside = L.size_text(c['bytes']) if c.get('bytes') is not None else 'its size was not known when it was locked (a stream)'
                    print('cMeta info:   holds:   the %s %s, %s (locked: %s)' % (c.get('kind'), c.get('name'), inside, L.size_text(d['bytes'])))
                    print('cMeta info:   locked:  %s, for %s%s' % (d['locked'], d['for'].get('key'), (' (%s)' % d['for'].get('team')) if d['for'].get('team') else ''))
                    for h in d['holders']:
                        print('cMeta info:   opens for %s%s' % (h['key'], (' - ' + h['who']) if h.get('who') else ''))
                    if d['not_sealed_for']:
                        print('cMeta info:   NOT for (their public half was not there when it was locked): %s' % ', '.join(d['not_sealed_for']))
                    print('cMeta info:   on this machine: %s' % (('it opens with ' + ', '.join(d['opens_here_with'])) if d['opens_here_with']
                                                                else 'no key here opens it'))
                return dict({'return': 0}, **d)

            if action == 'lock':
                if not key:
                    return {'return': 1, 'error': 'for which key? --key=<a person\'s or a team\'s key> (cx task run lock-file --action=keys lists them)'}
                r = L.lock(self.cm, target, key, to = to or None, keep = bool(keep), overwrite = bool(overwrite), say = say)
                if con:
                    print('cMeta info: locked: %s (%s, in %s)' % (r['locked'], L.size_text(r['locked_bytes']), L.time_text(r['seconds'])))
                    print('cMeta info:   it opens for: %s' % ', '.join(r['holders']))
                    if r['not_sealed_for']:
                        print('cMeta warning:   NOT for (their public half is not on this machine): %s' % ', '.join(r['not_sealed_for']))
                    if r['plain_removed']:
                        print('cMeta info:   the plain %s is removed (the locked file was read back whole first)' % r['content']['kind'])
                    elif r['plain_not_removed']:
                        print('cMeta warning:   the plain %s could NOT be removed (%s): remove it yourself' % (r['content']['kind'], r['plain_not_removed']))
                    else:
                        print('cMeta info:   the plain %s stays where it is (--keep)' % r['content']['kind'])
                return dict({'return': 0}, **r)

            # unlock: the engine asks the passphrase of my key at the console, hidden - when a person is there
            r = L.unlock(self.cm, target, identity = identity or None, to = to or None, overwrite = bool(overwrite),
                         passphrase_file = passphrase_file or None, passphrase_env = passphrase_env or None,
                         ask = bool(con and not quiet), say = say)
            if con:
                print('cMeta info: unlocked with %s: the %s %s (%s, in %s); the locked file stays'
                      % (r['with'], r['kind'], r['unlocked'], L.size_text(r['bytes']), L.time_text(r['seconds'])))
            return dict({'return': 0}, **r)

        except L.Failed as e:
            return {'return': 1, 'error': str(e).rstrip('. !')}
