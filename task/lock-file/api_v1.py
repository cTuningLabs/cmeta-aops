"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

lock-file - a file or a folder locked for the holders of a key, and unlocked again. For backups first: an archive
or a backup folder that lies on a drive or travels with a sync is read by nobody but the persons it was locked for.

    cx task run lock-file --action=keys                      the keys something can be locked for on this machine
                                                             (the short way: cxt list-keys)
    cx task run lock-file <file or folder> --key=<key>       lock it: <name>.locked beside it; the plain one goes
                                                             after the locked file was read back whole
    cx task run lock-file <file or folder>                   lock it for the default key: the key to lock for, when
                                                             this machine says one (cx protection.key lock_for), else
                                                             who I am on this machine
    cx task run lock-file <file or folder> --key             choose the key at the console (0: the default key)
    cx task run lock-file <name>.locked --action=status      what it holds, for whom, whether a key here opens it
    cx task run lock-file <name>.locked --action=unlock      unlock it with my own key (its passphrase is asked)

Several names, and wildcards (2026-12-12, the owner): `cxt lock-file D:\\backups\\*.zst --key=<key>`, `cxt unlock-file
*.locked`, or the names one after the other (what a Linux or macOS shell makes of a wildcard). Everything is
checked before the first file is touched; an unlock asks the passphrase once for all of them; each file is one line.

Locking asks nothing: no passphrase is needed to lock. The form of a locked file and what is asked of cMeta are in
src/cmeta_lock_file.py; _desc.yaml has the parameters. cMeta 0.46 or newer (the categories protection and
protection.key).
"""

import glob
import os
import re
import sys

from task_c36be4b9314a45e0.api.ctask import InitCTask

ACTIONS = ('lock', 'unlock', 'status', 'keys', 'check')
WILD = re.compile(r'[*?\[]')


def names_of(target, more):
    """The names as typed: the target, then the further words of the command line (arg3, arg4, ...) in their order.
    Returns (names, an error or '')."""
    extra = {k: v for k, v in (more or {}).items()}
    words = sorted((int(k[3:]), v) for k, v in extra.items() if re.fullmatch(r'arg\d+', k) and int(k[3:]) > 2)
    unknown = sorted(k for k in extra if not re.fullmatch(r'arg\d+', k) or int(k[3:]) <= 2)
    if unknown:
        return [], 'unknown parameter%s: %s' % ('s' if len(unknown) > 1 else '', ', '.join('--' + k for k in unknown))
    return [str(x) for x in ([target] if target else []) + [v for _, v in words] if str(x).strip()], ''


def expand(names, locked_ones):
    """Each name: a path that is there is taken as it is (a name may hold [ or ]); else one with * ? [ is a pattern,
    its matches in the order of their names - only the locked ones (`locked_ones` True), or only the others (False),
    the rest left out and counted. A pattern that matches nothing is an error. Returns (paths, left out, errors)."""
    paths, left, errors = [], 0, []
    for n in names:
        if os.path.exists(n) or not WILD.search(n):
            hits = [n]
        else:
            found = sorted(glob.glob(n))
            if not found:
                errors.append('nothing matches %s' % n)
                continue
            hits = [h for h in found if h.lower().endswith('.locked') == locked_ones]
            left += len(found) - len(hits)
            if not hits:
                errors.append('%s matches no %s' % (n, 'locked file' if locked_ones else 'file that is not locked already'))
        for h in hits:
            if os.path.normcase(os.path.abspath(h)) not in {os.path.normcase(os.path.abspath(p)) for p in paths}:
                paths.append(h)
    return paths, left, errors


def _alias(name):
    return str(name).rsplit(',', 1)[0]


def _names(k):
    """The words that name a key: alias,UID, its alias, its UID - as lock-file's --key takes them."""
    return (k['name'], _alias(k['name']), str(k['name']).rsplit(',', 1)[-1].strip().lower())


def _default_row(keys, me):
    """The row of a default key (who I am, or the key to lock for), or None when there is none or it is not one key
    of this machine. A name alias,UID is found by its UID: a key renamed since it was said is the same key, and a
    key that took its old alias is another one (names change, UIDs stay). An alias or a UID alone is found as it
    is written."""
    me = str(me or '').strip()
    if ',' in me:
        uid = me.rsplit(',', 1)[-1].strip().lower()
        mine = [k for k in keys if _names(k)[2] == uid]
    else:
        mine = [k for k in keys if me and me in _names(k)]
    return mine[0] if len(mine) == 1 else None


def _key_text(k, keys):
    """One key as list-keys says it: '<name> : <kind> "<who>" (<what it means here>)'."""
    aliases = [_alias(x['name']) for x in keys]

    def short(name):
        # a holder by its alias when that names one key here (each key is listed whole in the same list)
        return _alias(name) if aliases.count(_alias(name)) == 1 and any(x['name'] == name for x in keys) else name

    who = (' "%s"' % k['who']) if k.get('who') else ''
    if k['kind'] == 'team':
        said = 'a file locked for it opens for: %s' % (', '.join(short(n) for n in k['opens_for']) or 'nobody here')
        if k.get('not_here'):
            said += '; NOT for (their public half is not on this machine): %s' % ', '.join(k['not_here'])
        if k.get('itself'):
            said += '; and for the team itself (its public half is here): a holder given its key later opens it too'
    elif k.get('private_here'):
        said = 'private half here: it unlocks on this machine'
    elif k.get('opens_for'):
        said = 'public half only: a file can be locked for it here, and unlocked where its private half is'
    else:
        said = 'no public half here: nothing can be locked for it'
    return '%s : %s%s (%s)' % (k['name'], k['kind'], who, said)


def keys_listing(keys, me, where, lock = '', lock_where = ''):
    """The lines of `cxt list-keys` (= lock-file --action=keys): what is listed, the default key (who I am on this
    machine) or how to define it, the default key to lock for when one is said, then one line per key. `keys` as the
    action answers them; `me` the default key's name ('' when none is defined), `where` what says it; `lock` the
    key to lock for (protection_lock_for of the default config, cx protection.key lock_for; 2026-12-14) and
    `lock_where` what says it - '' when none is said: then the lines are those of before."""
    mine = _default_row(keys, me)
    unlocks_here = [k['name'] for k in keys if k['kind'] == 'person' and k.get('private_here')]
    used = 'cxt unlock-file opens with it, and cxt lock-file locks for it when no --key is given'
    target = _default_row(keys, lock) if lock else None
    if lock:
        used = 'cxt unlock-file opens with it (a lock with no --key is for the default key to lock for, below)'

    lines = ['Protection keys registered in cMeta on this machine (category protection.key):', '']
    if me:
        lines.append('Default key: %s' % (mine['name'] if mine else me))
        lines.append('  who I am here (said by %s):' % (where or 'cMeta'))
        lines.append('  %s' % used)
        if not mine:
            lines.append('  NOT a key of this machine: nothing can be locked for it here and nothing opens with it')
        elif mine['kind'] != 'person':
            lines.append('  NOT a person\'s key: who I am is a person\'s key whose private half is here')
        elif not mine.get('private_here'):
            lines.append('  its private half is NOT here: a file locked for it does not unlock on this machine')
        lines.append('  another one: cx protection.key identity <person key>')
    else:
        lines.append('Default key: not defined on this machine')
        lines.append('  it is who I am here: %s.' % used)
        lines.append('  Define it with a person\'s key whose private half is here:')
        lines.append('    cx protection.key identity %s' % (unlocks_here[0] if len(unlocks_here) == 1 else '<person key>'))
        lines.append('  (the same as: cx config set default --meta.protection_identity=<person key>)')
    lines.append('')

    if lock:
        # the key a file is locked FOR when no --key is given, apart from who I am: a person's or a team's key
        lines.append('Default key to lock for: %s' % (target['name'] if target else lock))
        lines.append('  said by %s:' % (lock_where or 'cMeta'))
        lines.append('  cxt lock-file and cx protection encode lock for it when no --key is given')
        if not target:
            lines.append('  NOT a key of this machine: a lock with no --key is refused - nothing is locked for another key instead')
        elif target['kind'] == 'team' and not target.get('itself'):
            lines.append('  no public half of this team is here: cxt lock-file locks for its holders; cx protection encode refuses it '
                         'until a holder records the half (cx protection.key team "%s" --public)' % target['name'])
        elif target['kind'] == 'person' and not target.get('private_here'):
            lines.append('  its private half is NOT here: a file locked for it does not unlock on this machine')
        lines.append('  another one: cx protection.key lock_for <key>; none (lock for who I am): cx protection.key lock_for --unset')
        lines.append('')

    if not keys:
        lines.append('No key on this machine: cx protection.key person <repository>:<name> makes a person\'s key')
        return lines
    lines.append('All keys (%d):' % len(keys))
    for k in keys:
        marks = (['the default key'] if k is mine else []) + (['the default key to lock for'] if k is target else [])
        lines.append('* %s%s' % (_key_text(k, keys), ('  <- ' + ', and '.join(marks)) if marks else ''))
    return lines


def key_choices(keys, me):
    """`--key` with no value: the keys a file can be locked for, numbered - 0 the default key when there is one
    (2026-12-12, the owner: "0 - default one - always if exists"), then the others sorted by name from 1.
    Returns [(number, row)]."""
    can = [k for k in keys if k.get('opens_for')]
    mine = _default_row(can, me)
    rest = sorted((k for k in can if k is not mine), key = lambda k: (k['name'].lower(), k['name']))
    return ([(0, mine)] if mine else []) + list(enumerate(rest, 1))


def choice_lines(keys, choices):
    """The lines that offer the choices: what is asked, one numbered key per line as list-keys says it."""
    lines = ['Which key should it be locked for?', '']
    for n, k in choices:
        lines.append('  %d) %s%s' % (n, _key_text(k, keys), '  <- the default key' if n == 0 else ''))
    lines.append('')
    return lines


def pick_key(keys, choices, ask, say = print):
    """The key a person chooses at the console: a number, Enter for 0 (the default key, when it is offered), or a key's
    name; anything else is asked again. `ask(prompt)` returns the line typed and raises EOFError when the input ended.
    Returns (name, error)."""
    if not choices:
        return '', 'no key on this machine that a file can be locked for (cxt list-keys)'
    for line in choice_lines(keys, choices):
        say(line)
    by_number = dict(choices)
    prompt = 'Select a key [%s]: ' % ('0' if 0 in by_number else '1-%d' % len(choices))
    while True:
        try:
            typed = str(ask(prompt) or '').strip()
        except EOFError:
            return '', 'no key was chosen (the input ended): nothing was locked'
        except KeyboardInterrupt:
            return '', 'no key was chosen (stopped): nothing was locked'
        if not typed and 0 in by_number:
            return by_number[0]['name'], ''
        if typed.isdigit() and int(typed) in by_number:
            return by_number[int(typed)]['name'], ''
        hits = [k for _, k in choices if typed and typed in _names(k)]
        if len(hits) == 1:
            return hits[0]['name'], ''
        say('  "%s" is not one of them: a number from the list%s, or a key\'s name' % (typed, ' (Enter for 0)' if 0 in by_number else ''))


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
            action: str = '',          # lock (default for a plain file or folder) | unlock | status (default for a locked file) | keys | check (opens it in memory, writes nothing)
            key: str = '',             # lock: the key it is locked for - a person's, or a team's (then every holder opens it); default: the key to lock for, else who I am.
            identity: str = '',        # Who I am for this command (default: who I am on this machine): unlock opens with it, a lock with no --key is for it.
            to: str = '',              # The file to make instead of the usual name beside the source.
            keep: bool = False,        # lock: leave the plain file or folder where it is.
            overwrite: bool = False,   # Replace an output that is there.
            passphrase_file: str = '', # unlock: a file whose first line is the passphrase of my key (a test, a script).
            passphrase_env: str = '',  # unlock: the environment variable that holds it.
            repeat: str = '',          # unlock: how many times the passphrase typed at the console is asked when it does not open (cMeta's 3 without it; cMeta 0.48.1+).
            unparsed = None,
            **more                     # arg3, arg4, ...: further names (what a shell makes of a wildcard)
    ):
        """
        Lock a file or a folder for the holders of a key, look at a locked file, or unlock it - one name, several
        names, or a wildcard:

            cxt lock-file --action=keys
            cxt lock-file D:\\backups\\my-vm-20261203.tar.zst --key=my-team-key
            cxt lock-file D:\\backups\\*.tar.zst --key=my-team-key
            cxt lock-file D:\\backups\\my-vm-20261203.tar.zst.locked
            cxt lock-file D:\\backups\\*.locked --action=unlock
            cxt lock-file D:\\keys\\recovery-key.locked --action=check     (opens in memory only: nothing written or shown)
        """
        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        L = _core()

        # the lines of a lock, an unlock or a look are the command's own answer: plain, without "cMeta info:"; a
        # warning begins with WARNING: (2026-12-12, the owner: "it's not informative and distracts me")
        def say(text):
            if con:
                print(text, flush = True)

        # a step of more than 3 s says how far it is: a bar redrawn in place at a console, a line every 10 s elsewhere
        try:
            bar = bool(con and sys.stdout.isatty())
        except (AttributeError, ValueError):
            bar = False

        names, error = names_of(target, more)
        if error:
            return {'return': 1, 'error': error}

        action = str(action or '').strip().lower()
        if not action:
            ends = {n.lower().endswith(L.EXTENSION) for n in names}
            if len(ends) > 1:
                return {'return': 1, 'error': 'the names are locked files and others: say what to do, --action=lock, unlock or status'}
            action = 'keys' if not names else ('status' if True in ends else 'lock')
        if action not in ACTIONS:
            return {'return': 1, 'error': 'the action "%s" is not one of %s' % (action, ', '.join(ACTIONS))}

        try:
            if action == 'keys':
                keys, me, where, lock, lock_where = self._keys(L)
                if con:
                    # plain lines, the command's own answer (2026-12-12, the owner: "cMeta info:" before every line
                    # distracts): what it is, the default key - or how to define it - the default key to lock for
                    # when one is said (2026-12-14), then one line per key
                    print('\n'.join(keys_listing(keys, me, where, lock, lock_where)))
                answer = {'return': 0, 'identity': me, 'identity_from': where or None, 'keys': keys}
                if lock:
                    answer.update({'lock_for': lock, 'lock_for_from': lock_where})
                return answer

            if not names:
                return {'return': 1, 'error': 'which file? cxt lock-file <file or folder> [--key=<key>]'}

            # a wildcard takes the locked files for an unlock or a status, the others for a lock
            paths, left, errors = expand(names, locked_ones = action != 'lock')
            if errors:
                return {'return': 1, 'error': '; '.join(errors)}
            if left and con:
                print('%d of the matches left out: %s' % (left, 'not locked' if action != 'lock' else 'locked already'))
            several = len(paths) > 1
            if several and to:
                return {'return': 1, 'error': '--to names one file: leave it out for %d files (each is made beside its own)' % len(paths)}

            if action == 'status':
                files, failed = [], []
                for path in paths:
                    try:
                        d = L.describe(self.cm, path)
                    except L.Failed as e:
                        failed.append({'file': path, 'error': str(e).rstrip('. !')})
                        if not several:
                            raise
                        if con:
                            print('WARNING: %s: %s' % (path, failed[-1]['error']))
                        continue
                    files.append(d)
                    if con:
                        c = d['content']
                        print('%s' % d['file'])
                        inside = L.size_text(c['bytes']) if c.get('bytes') is not None else 'its size was not known when it was locked (a stream)'
                        print('  holds:   the %s %s, %s (locked: %s)' % (c.get('kind'), c.get('name'), inside, L.size_text(d['bytes'])))
                        print('  locked:  %s, for %s%s' % (d['locked'], d['for'].get('key'), (' (%s)' % d['for'].get('team')) if d['for'].get('team') else ''))
                        for h in d['holders']:
                            print('  opens for %s%s' % (h['key'], (' - ' + h['who']) if h.get('who') else '') if h.get('kind') != 'team' else
                                  '  opens for the team %s itself%s: whoever holds its key' % (h['key'], (' - ' + h['who']) if h.get('who') else ''))
                        if d['not_sealed_for']:
                            print('  NOT for (their public half was not there when it was locked): %s' % ', '.join(d['not_sealed_for']))
                        print('  on this machine: %s' % (('it opens with ' + ', '.join(d['opens_here_with'])) if d['opens_here_with']
                                                                    else 'no key here opens it'))
                if not several:
                    return dict({'return': 0}, **files[0])
                return self._many({'files': files, 'failed': failed}, 'looked at', len(paths))

            if action == 'lock':
                default_from = ''
                if key is True:
                    # --key with no value: the keys to choose from, at the console (2026-12-12, the owner): 0 the default
                    # key when there is one (--identity, else the key to lock for, else who I am: what a lock with no
                    # --key takes), then the others sorted, each as list-keys says it
                    keys, me, _, lock, _ = self._keys(L)
                    choices = key_choices(keys, identity or lock or me)
                    asks = getattr(self.cm.utils.sys, 'console_input', None)
                    person = bool(con and not quiet and (asks() if asks else sys.stdin.isatty()))
                    if not person:
                        if con:
                            print('\n'.join(choice_lines(keys, choices)))
                        return {'return': 1, 'error': '--key with no value asks at a console, and none is here: --key=<key> (cxt list-keys lists them)'}
                    key, error = pick_key(keys, choices, input)
                    if error:
                        return {'return': 1, 'error': error}
                    print('')
                elif not key:
                    # no --key: the default key - who I am on this machine (2026-12-12, the owner expected it): such a
                    # file always opens here. Said as a warning. Before who I am comes the
                    # key to lock for, when this machine says one (2026-12-14: protection_lock_for of the default
                    # config, cx protection.key lock_for <key>) - a person's or a team's key, apart from who I am.
                    # --identity on the command comes first: a word of the command goes before a setting.
                    lock = False
                    if identity:
                        key, where = identity, '--identity'
                    else:
                        st = L.Engine(self.cm).status()
                        key, where = L.Engine.lock_for(st)
                        lock = bool(key)
                        if lock and len(L.keys_named(st.get('keys') or [], key)) != 1:
                            # never another key instead: a key to lock for that is gone is said, and nothing is locked
                            return {'return': 1, 'error': 'the default key to lock for, %s (said by %s), is not one key of this machine: '
                                                          'nothing was locked. --key=<key> names another one (cxt list-keys lists them); '
                                                          'cx protection.key lock_for <key> says another default, cx protection.key '
                                                          'lock_for --unset removes it (a lock is then for who I am)' % (key, where)}
                        if not lock:
                            key, where = str(st.get('identity_now') or st.get('identity') or ''), str(st.get('identity_from') or '')
                    if not key:
                        return {'return': 1, 'error': 'for which key? --key=<a person\'s or a team\'s key>, or --key alone to choose one '
                                                      '(cxt list-keys lists them). Without --key a lock is for the default key, and none '
                                                      'is defined on this machine: cx protection.key identity <person key> defines it'}
                    default_from = where
                    if con:
                        print('WARNING: the key %s is used by default (%s on this machine, said by %s): --key=<key> locks for another one, '
                              '--key alone lists the keys to choose from' % (key, 'the key to lock for' if lock else 'who I am', where))
                if several:
                    if con:
                        print('%d to lock for %s' % (len(paths), key))
                    r = L.lock_many(self.cm, paths, key, keep = bool(keep), overwrite = bool(overwrite), say = say, bar = bar)
                    made, holders, missing, itself = r['locked'], r['holders'], r['not_sealed_for'], r.get('for_team_itself')
                else:
                    one = L.lock(self.cm, paths[0], key, to = to or None, keep = bool(keep), overwrite = bool(overwrite), say = say, bar = bar)
                    made, holders, missing, itself = [one], one['holders'], one['not_sealed_for'], one.get('for_team_itself')
                if con:
                    # the line of each file was its last word; what holds for all of them is said once
                    print('  %s for: %s' % ('they open' if several else 'it opens', ', '.join(holders) or 'no holder here'))
                    if itself:
                        print('  and for the team %s itself: whoever holds its key opens %s, a holder given the key later too'
                              % (itself, 'them' if several else 'it'))
                    if missing:
                        print('WARNING: NOT for (their public half is not on this machine): %s' % ', '.join(missing))
                    removed = [x for x in made if x['plain_removed']]
                    if removed:
                        print('  %s (%s read back whole first)' % (
                            'the plain %s is removed' % removed[0]['content']['kind'] if not several else '%d plain ones are removed' % len(removed),
                            'the locked file was' if not several else 'each locked file was'))
                    for x in made:
                        if x['plain_not_removed']:
                            print('WARNING: the plain %s %s could NOT be removed (%s): remove it yourself'
                                  % (x['content']['kind'], x['content']['name'], x['plain_not_removed']))
                    if keep and made:
                        print('  the plain %s where %s (--keep)' % ('one stays' if not several else 'ones stay', 'it is' if not several else 'they are'))
                # a lock with no --key names the key it took and what said it, as cx protection encode does
                said = {'default_key': made[0]['for'].get('key') if made else key, 'default_key_from': default_from} if default_from else {}
                if not several:
                    return dict({'return': 0}, **made[0], **said)
                return dict(self._many(r, 'locked', len(paths)), **said)

            # check: opened with my key in memory and read to its end, written nowhere - whether it opens, nothing of
            # what it holds (a sealed secret proven without a plain copy; 2027-01-01)
            if action == 'check':
                if to:
                    return {'return': 1, 'error': 'a check writes nothing: --to has no place here (--action=unlock makes a file)'}
                if several:
                    r = L.check_many(self.cm, paths, identity = identity or None, passphrase_file = passphrase_file or None,
                                     passphrase_env = passphrase_env or None, ask = bool(con and not quiet), say = say, bar = bar,
                                     repeat = repeat or None)
                    if con:
                        print('  with %s; nothing was written' % r['with'])
                    return self._many(r, 'checked', len(paths))
                r = L.check(self.cm, paths[0], identity = identity or None, passphrase_file = passphrase_file or None,
                            passphrase_env = passphrase_env or None, ask = bool(con and not quiet), say = say, bar = bar,
                            repeat = repeat or None)
                return dict({'return': 0}, **r)

            # unlock: the engine asks the passphrase of my key at the console, hidden - when a person is there; once
            # for all the files
            if several:
                if con:
                    print('%d locked files to unlock' % len(paths))
                r = L.unlock_many(self.cm, paths, identity = identity or None, overwrite = bool(overwrite),
                                  passphrase_file = passphrase_file or None, passphrase_env = passphrase_env or None,
                                  ask = bool(con and not quiet), say = say, bar = bar, repeat = repeat or None)
                if con:
                    print('  with %s; the locked files stay' % r['with'])
                return self._many(r, 'unlocked', len(paths))

            r = L.unlock(self.cm, paths[0], identity = identity or None, to = to or None, overwrite = bool(overwrite),
                         passphrase_file = passphrase_file or None, passphrase_env = passphrase_env or None,
                         ask = bool(con and not quiet), say = say, bar = bar, repeat = repeat or None)
            if con:
                print('  with %s; the locked file stays' % r['with'])
            return dict({'return': 0}, **r)

        except L.Failed as e:
            return {'return': 1, 'error': str(e).rstrip('. !')}

    def _keys(self, L):
        """The keys of this machine as the action keys answers them, the default key (who I am), what says it, the
        default key to lock for ('' when none is said) and what says it."""
        st = L.Engine(self.cm).status()
        rows = list(st.get('keys') or [])
        me, where = str(st.get('identity_now') or st.get('identity') or ''), str(st.get('identity_from') or '')
        lock, lock_where = L.Engine.lock_for(st)
        keys = []
        for k in rows:
            if k.get('kind') == 'person':
                keys.append({'name': k['name'], 'kind': 'person', 'who': k.get('who') or '', 'opens_for': [k['name']] if k.get('public') else [],
                             'private_here': str(k.get('private')).startswith(('sealed by', 'a plain file'))})
            elif k.get('kind') == 'team':
                _, there, missing = L.holders_of(rows, k['name'])
                keys.append({'name': k['name'], 'kind': 'team', 'who': k.get('team') or '', 'opens_for': [h['name'] for h in there],
                             'not_here': missing, 'itself': L.team_public_of(k) is not None})
        return keys, me, where, lock, lock_where

    def _many(self, r, done, count):
        """The answer for several files: every file was tried; those that failed make it an error, listed by name."""
        failed = r.get('failed') or []
        if not failed:
            return dict({'return': 0}, **r)
        return dict(r, **{'return': 1, 'error': '%d of %d files NOT %s: %s' % (
            len(failed), count, done, '; '.join('%s (%s)' % (os.path.basename(f['file']), f['error']) for f in failed))})
