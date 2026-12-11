"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

library-caches: the cache folders of the GPU libraries of a run (flashinfer, Triton, TorchInductor, vLLM, CUDA's JIT)
in a cMeta cache entry or the temporary folder instead of the home - set for the steps after it, shown, emptied.
The libraries and their variables are data (_desc.yaml: libraries); so are the network file systems.
"""

import getpass
import os
import re
import shutil
import subprocess
import sys
import tempfile

from task_c36be4b9314a45e0.api.ctask import InitCTask

ACTIONS = ('set', 'show', 'clean')
PLACES = ('auto', 'cmeta', 'tmp', 'home')


def unescape_mount(text):
    """A mount point as /proc/mounts writes it: a space is \\040, a tab \\011, a backslash \\134."""
    return re.sub(r'\\([0-7]{3})', lambda m: chr(int(m.group(1), 8)), text)


def mount_of(path, entries):
    """The (mount point, file system type) of the longest mount point that holds path; entries: [(point, type)]."""
    path = path.replace('\\', '/').rstrip('/') or '/'
    best = None
    for point, fstype in entries:
        p = point.rstrip('/') or '/'
        if path == p or path.startswith(p if p.endswith('/') else p + '/') or p == '/':
            if best is None or len(p) > len(best[0]):
                best = (p, fstype)
    return best


def linux_mounts(text):
    """[(mount point, type)] of /proc/mounts' text: "<source> <point> <type> <options> 0 0" per line."""
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            out.append((unescape_mount(parts[1]), parts[2]))
    return out


def darwin_mounts(text):
    """[(mount point, type)] of macOS's "mount" output: "<source> on <point> (<type>, <options>)" per line."""
    out = []
    for line in text.splitlines():
        m = re.match(r'^.+? on (.+) \(([^,)]+)', line)
        if m:
            out.append((m.group(1), m.group(2).strip()))
    return out


def file_system(path, system = None, read = None):
    """
    The file system type of the place that holds path, and how it was known: (type or None, how).
    system: linux | darwin | windows (default: this one); read: a function name -> text, for tests.
    """
    system = system or ('windows' if os.name == 'nt' else 'darwin' if sys.platform == 'darwin' else
                        'linux' if sys.platform.startswith('linux') else sys.platform)
    path = os.path.abspath(path) if read is None else path
    if system == 'windows':
        if path.startswith('\\\\') or path.startswith('//'):
            return 'unc', 'a UNC path'
        if read is not None:
            return read('drive_type'), 'the drive type'
        try:
            import ctypes
            kind = ctypes.windll.kernel32.GetDriveTypeW(os.path.splitdrive(path)[0] + '\\')
            return ('remote' if kind == 4 else 'local'), 'the drive type'
        except (OSError, AttributeError, ImportError, ValueError):
            return None, 'the drive type could not be read'
    try:
        if system == 'linux':
            text = read('mounts') if read else open('/proc/mounts', encoding = 'utf-8', errors = 'replace').read()
            found = mount_of(path if read else os.path.realpath(path), linux_mounts(text))
            return (found[1], '/proc/mounts') if found else (None, 'not in /proc/mounts')
        if system == 'darwin':
            text = read('mount') if read else subprocess.run(['/sbin/mount'], capture_output = True, text = True,
                                                              stdin = subprocess.DEVNULL, timeout = 30).stdout
            found = mount_of(path if read else os.path.realpath(path), darwin_mounts(text))
            return (found[1], 'mount') if found else (None, 'not in the output of mount')
    except (OSError, subprocess.SubprocessError):
        return None, 'the mounts could not be read'
    return None, f'not known on {system}'


def is_network(fstype, network_types):
    """True / False for a known type, None for an unknown one."""
    if fstype is None:
        return None
    if fstype in ('unc', 'remote'):
        return True
    if fstype == 'local':
        return False
    return fstype.lower() in {str(t).lower() for t in network_types}


def folders_of(libraries, root):
    """{library: {variable: <root>/<folder>}} from the data of _desc.yaml."""
    out = {}
    for lib, spec in (libraries or {}).items():
        out[lib] = {var: os.path.normpath(os.path.join(root, str(sub))) for var, sub in ((spec or {}).get('variables') or {}).items()}
    return out


def size_of(folder):
    """(bytes, files) under folder; (0, 0) when it is not there."""
    total = files = 0
    for top, _, names in os.walk(folder):
        for n in names:
            try:
                total += os.lstat(os.path.join(top, n)).st_size
                files += 1
            except OSError:
                pass
    return total, files


def inside(folder, root):
    """folder is root itself or under it (real paths)."""
    f, r = os.path.realpath(folder), os.path.realpath(root)
    return f == r or f.startswith(r.rstrip(os.sep) + os.sep)


def empty_folder(folder, root):
    """The content of folder removed, the folder kept; never anything outside root. -> (files removed, errors)."""
    if not inside(folder, root) or os.path.realpath(folder) == os.path.realpath(root):
        return 0, [f'{folder}: not a folder of this task under {root}']
    removed, errors = 0, []
    if not os.path.isdir(folder):
        return 0, []
    for name in os.listdir(folder):
        p = os.path.join(folder, name)
        try:
            if os.path.isdir(p) and not os.path.islink(p):
                removed += size_of(p)[1]
                shutil.rmtree(p)
            else:
                os.remove(p)
                removed += 1
        except OSError as e:
            errors.append(f'{p}: {e}')
    return removed, errors


def human(n):
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1000 or unit == 'TB':
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1000.0


class CTask(InitCTask):
    """
    The cache folders of the GPU libraries of a run, away from the home.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def _entry(self, make):
        """The folder of this task's cMeta cache entry: made when make, else None when there is none yet."""
        p = {'category': self.cmeta['uses_categories']['cache'], 'command': 'get' if make else 'find',
             'arg1': 'task--library-caches', 'tags': ['task', 'c36be4b9314a45e0', 'library-caches', '49deaf0918e1483a']}
        r = self.cm.access(p)
        if r['return'] == 16 and not make:
            return {'return': 0, 'path': None}
        if r['return'] > 0:
            return r
        path = r['artifact']['path'] if make else r['artifacts'][0]['path']
        return {'return': 0, 'path': path}

    ############################################################
    def _place(self, place, desc, make):
        """{'place': cmeta | tmp | home, 'root': folder or None, 'why': text} for the asked place."""
        why = ''
        if place == 'auto':
            home = getattr(self.cm, 'home_path', None) or ''
            fstype, how = file_system(home) if home else (None, "cMeta's home is not known")
            net = is_network(fstype, desc.get('network_file_systems') or [])
            if net:
                place, why = 'tmp', f"cMeta's home {home} is on a network file system ({fstype}, {how})"
            elif net is None:
                place, why = 'cmeta', f"the file system of cMeta's home is not known ({how}): the cache entry"
            else:
                place, why = 'cmeta', f"cMeta's home is on a local file system ({fstype}, {how})"
        if place == 'home':
            return {'return': 0, 'place': 'home', 'root': None, 'why': why or 'asked: each library keeps its own default'}
        if place == 'tmp':
            name = str(desc.get('tmp_folder') or 'cmeta-library-caches-{user}').replace('{user}', getpass.getuser())
            return {'return': 0, 'place': 'tmp', 'root': os.path.join(tempfile.gettempdir(), name),
                    'why': why or 'asked'}
        r = self._entry(make)
        if r['return'] > 0:
            return r
        return {'return': 0, 'place': 'cmeta', 'root': r['path'], 'why': why or 'asked'}

    ############################################################
    def run(self,
            ctx: dict,             # cMeta context
            action: str = 'set',   # set | show | clean
            place: str = 'auto',   # auto | cmeta | tmp | home
            yes: bool = False,     # clean: no question
    ):
        """
        The cache folders of the GPU libraries of a run (flashinfer, Triton, TorchInductor, vLLM, CUDA's JIT) away
        from the home: set for the steps after it, shown, or emptied.

            cx task run library-caches [--place=auto|cmeta|tmp|home]
            cx task run library-caches show [--place=...]
            cx task run library-caches clean [--place=...] [--yes]

        Returns: place, root, why, caches ({library: {variable: folder}}) and, for set, the variables in
        _aggregate.env for the steps after it.
        """
        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        action = str(action or 'set').strip().lower()
        place = str(place or 'auto').strip().lower()
        if action not in ACTIONS:
            return self.cm.error(f'library-caches: the action is one of {", ".join(ACTIONS)} (got "{action}")')
        if place not in PLACES:
            return self.cm.error(f'library-caches: --place is one of {", ".join(PLACES)} (got "{place}")')

        r = self.cm.utils.files.safe_read_file(os.path.join(os.path.dirname(os.path.abspath(__file__)), '_desc.yaml'))
        if r['return'] > 0:
            return r
        desc = r['data'] or {}
        libraries = desc.get('libraries') or {}

        r = self._place(place, desc, make = (action == 'set'))
        if r['return'] > 0:
            return r
        where, root, why = r['place'], r['root'], r['why']

        if where == 'home' or root is None:
            caches = {lib: {var: None for var in ((spec or {}).get('variables') or {})} for lib, spec in libraries.items()}
            if con:
                if where == 'home':
                    print(f'cMeta info: library-caches: nothing set - each library keeps its own default ({why})')
                else:
                    print(f'cMeta info: library-caches: no cache entry of this task yet - the first run that sets the '
                          f'caches makes it ({why})')
            return {'return': 0, 'place': where, 'root': None, 'why': why, 'caches': caches}

        caches = folders_of(libraries, root)

        if action == 'set':
            env = {}
            for lib, variables in caches.items():
                for var, folder in variables.items():
                    os.makedirs(folder, exist_ok = True)
                    env[var] = folder
            if con:
                print(f'cMeta info: library-caches: {len(env)} variables of {len(caches)} libraries -> {root} ({where}: {why})')
            return {'return': 0, 'place': where, 'root': root, 'why': why, 'caches': caches, 'env': env,
                    '_aggregate': {'env': dict(env)}}

        if action == 'show':
            rows = []
            for lib, variables in caches.items():
                for var, folder in variables.items():
                    b, n = size_of(folder)
                    rows.append({'library': lib, 'variable': var, 'folder': folder, 'bytes': b, 'files': n,
                                 'exists': os.path.isdir(folder)})
            if con:
                print(f'library-caches: {where} - {root}')
                print(f'  ({why})')
                for row in rows:
                    size = f'{human(row["bytes"])} in {row["files"]} files' if row['exists'] else 'not made yet'
                    print(f'  {row["library"]:<14} {row["variable"]:<26} {row["folder"]}  {size}')
            return {'return': 0, 'place': where, 'root': root, 'why': why, 'caches': caches, 'rows': rows}

        # clean: the folders this task set, emptied; never anything outside its root
        folders = sorted({f for v in caches.values() for f in v.values()}, key = len, reverse = True)
        if not (yes or quiet):
            ask = getattr(self.cm.utils.sys, 'console_input', None)
            person = ask() if ask else (sys.stdin is not None and sys.stdin.isatty())
            if not person:
                return self.cm.error('library-caches clean: no person at the console to ask - add --yes (or -q)')
            answer = input(f'cMeta info: empty the {len(folders)} cache folders under {root}? [y/N] ').strip().lower()
            if answer not in ('y', 'yes'):
                if con:
                    print('cMeta info: library-caches: nothing emptied')
                return {'return': 0, 'place': where, 'root': root, 'why': why, 'caches': caches, 'removed': 0}
        removed, errors = 0, []
        for folder in folders:
            n, e = empty_folder(folder, root)
            removed += n
            errors += e
        if con:
            print(f'cMeta info: library-caches: {removed} files removed under {root}')
        for e in errors:
            print(f'cMeta warning: library-caches: {e}')
        return {'return': 0, 'place': where, 'root': root, 'why': why, 'caches': caches, 'removed': removed,
                'errors': errors}
