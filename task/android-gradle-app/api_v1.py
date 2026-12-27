"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.
"""

import hashlib
import json
import os
import re
import shlex
from pathlib import Path

from cmeta.utils.files import PathLock
from task_c36be4b9314a45e0.api.ctask import InitCTask


def safe_suffix(value):
    parts = str(value).replace('\\', '/').split('/')
    if any(p in ('.', '..') or ':' in p for p in parts) or str(value).startswith(('/', '\\')):
        raise ValueError('artifact subpaths must be relative, without . or ..')
    return [p for p in parts if p]


def select_device(output, serial=''):
    devices = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[1] in ('device', 'unauthorized', 'offline', 'recovery', 'sideload'):
            devices[fields[0]] = fields[1]
    if serial:
        if devices.get(serial) != 'device':
            raise ValueError('ADB device %s is %s; unlock it and authorize USB debugging' %
                             (serial, devices.get(serial, 'not connected')))
        return serial
    if len(devices) != 1:
        raise ValueError('select one connected device with --serial=<serial>; ADB reports: ' +
                         (', '.join('%s (%s)' % x for x in devices.items()) or 'no devices'))
    return select_device(output, next(iter(devices)))


def gradle_task(module, flavor, variant):
    """The Gradle task that assembles a variant: ':app:assembleDebug', ':assembleVulkanDebug' (module ':' is the root
    project, a product flavor comes before the build type)."""
    name = 'assemble' + (flavor[:1].upper() + flavor[1:] if flavor else '') + variant.title()
    return ':' + name if module == ':' else ':' + module + ':' + name


def apk_output_dir(outputs, module, flavor, variant):
    """Where Gradle writes the APK of a variant, below the outputs this task moves out of the source tree (the root
    project's build folder is outputs/_root): outputs/<module>/outputs/apk/[<flavor>/]<variant>. A folder named with
    other capitals (a flavor declared "vulkan" and asked "Vulkan") is found as well."""
    base = outputs / ('_root' if module == ':' else module) / 'outputs/apk'
    wanted = base / flavor / variant if flavor else base / variant
    if wanted.is_dir() or not base.is_dir():
        return wanted
    for metadata in sorted(base.rglob('output-metadata.json')):
        parts = [p.lower() for p in metadata.parent.relative_to(base).parts]
        if parts == [p.lower() for p in ([flavor] if flavor else []) + [variant]]:
            return metadata.parent
    return wanted


def init_script(outputs, ndk_path='', native_dir=''):
    """The Gradle init script of a build: every project's build folder below the outputs of the workspace and, with an
    NDK named, that NDK for every Android project (android.ndkPath, set as the plugin is applied: before the project's
    own android block, whose ndkVersion it must match); with a native folder named, the native build files of every
    Android project below it (externalNativeBuild's buildStagingDirectory of CMake and ndk-build, <native_dir>/<project>;
    by default AGP keeps them in the project's .cxx)."""
    escaped = json.dumps(str(outputs).replace('\\', '/'))
    text = ('gradle.beforeProject { p ->\n'
            '    def relative = p.path == ":" ? "_root" : p.path.substring(1).replace(":", "/")\n'
            '    p.layout.buildDirectory.set(new File(%s, relative))\n' % escaped)
    settings = []
    if ndk_path:
        settings.append('p.android.ndkPath = %s' % json.dumps(str(ndk_path).replace('\\', '/')))
    if native_dir:
        staging = 'new File(%s, relative)' % json.dumps(str(native_dir).replace('\\', '/'))
        settings.append('p.android.externalNativeBuild.cmake.buildStagingDirectory = ' + staging)
        settings.append('p.android.externalNativeBuild.ndkBuild.buildStagingDirectory = ' + staging)
    if settings:
        text += ('    ["com.android.application", "com.android.library"].each { id ->\n'
                 '        p.plugins.withId(id) {\n' +
                 ''.join('            %s\n' % s for s in settings) +
                 '        }\n'
                 '    }\n')
    return text + '}\n'


def native_folder(places, workspace):
    """The folder of the native build files for --native_dir=file-cache: <file cache>/android-native/<12 hex digits of
    the build workspace> - short, the same for every build of that workspace. places: the file cache of cMeta's
    configuration (global.init.file_cache); none is an error, as is a file cache that cannot be used."""
    if not str(places or '').strip():
        raise ValueError('--native_dir=file-cache needs a file cache (cx config set task "--meta.file_cache=<folder>"); '
                         'or give --native_dir=<a short folder>')
    from task_c36be4b9314a45e0.api.ctask import file_cache_folder   # here: the offline tests load this file alone
    r = file_cache_folder(places, 'android-native')
    if r.get('return', 0) > 0 or not r.get('path'):
        raise ValueError(r.get('error') or 'no file cache folder for --native_dir=file-cache')
    digest = hashlib.sha256(str(workspace).encode('utf-8')).hexdigest()[:12]
    return Path(r['path']) / 'android-native' / digest


def long_path_hint(source, windows, native):
    """A plain hint after a failed build on Windows that compiled native code in the project's own .cxx: ninja cannot
    make an object folder whose path is over the limit of the system (CMake names an object of a source outside the
    project, such as the NDK's native_app_glue, after its whole path) - "ninja: error: mkdir(...): No such file or
    directory" in the output above."""
    if windows and not native and (source / '.cxx').is_dir():
        return (' (when ninja said "mkdir(...): No such file or directory", a path was too long for Windows: give the '
                'native build files a short folder with --native_dir=file-cache or --native_dir=<a short folder>)')
    return ''


def install_hint(output, serial):
    """What to do when Android refused an install: an app of the same ID signed with another key stays as it is (cMeta
    never removes an app and its data by itself) - the command that removes it, or how to start the one installed."""
    m = re.search(r'INSTALL_FAILED_UPDATE_INCOMPATIBLE: Existing package (\S+) signatures', output or '')
    if not m:
        return ''
    package = m.group(1)
    return (f' - the app {package} on the device was signed with another key (an earlier build\'s debug key, or another '
            f'machine\'s). Start the installed one (--cmd=launch), or remove it with its data and deploy again: '
            f'cx tool run adb -- -s {serial} uninstall {package}')


def valid_package(package):
    """An Android application ID: two or more Java names joined by dots (org.khronos.openxr.hello_xr.vulkan)."""
    return bool(re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+', package or ''))


def licence_hint(root):
    """A plain hint after a failed build with an SDK whose licences were not accepted: Gradle installs nothing into it
    (the platform, build-tools, CMake a project asks for). cMeta's own SDK takes the user's word for them."""
    if (Path(root) / 'licenses' / 'android-sdk-license').is_file():
        return ''
    return (' (the Android SDK in %s has no accepted licences, so Gradle could not install what the project asks: '
            'accept them in cMeta\'s own SDK with --use.google-android-sdk-command-line-tools.with.accept_eula=yes - '
            'your acceptance of https://developer.android.com/studio/terms)' % root)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def source_inputs(root):
    """All inputs, including Android XML/resources and Gradle files, without copied outputs.

    The program driver hashes declared files. Signing files are only hashed, never read
    into its JSON records; their paths/digests let a changed signing setup invalidate a build.
    """
    files = []
    for directory, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(('.', 'tmp')) and
                         d not in ('build', '__pycache__', 'node_modules') and
                         not (Path(directory) / d).is_symlink())
        for name in sorted(names):
            path = Path(directory) / name
            if not name.startswith('.') and not path.is_symlink():
                files.append(path.relative_to(root).as_posix())
    return files


class CTask(InitCTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path=__file__, **kwargs)

    def access(self, ctx, category, command, **params):
        return self.cm.access(dict(category=self.cmeta['uses_categories'][category],
                                   command=command, ctx=ctx, **params))

    def project(self, ctx, project_cref, project_dir):
        # An explicit directory overrides the recipe's cRef, useful for source snapshots in CI.
        if project_dir:
            path = Path(project_dir).expanduser().resolve()
            return path, str(path)
        reference, _, suffix = project_cref.replace('\\', '/').partition('/')
        category, sep, name = reference.partition('::')
        if not sep or not name:
            raise ValueError('give --project_cref=category::artifact[/subpath] or --project_dir=<directory>')
        r = self.cm.access(dict(category=category, command='find', arg1=name, con=False))
        if self.cm.catch_error(r, fail16=True):
            raise ValueError(r.get('error', 'project artifact was not found'))
        artifacts = r.get('artifacts', [])
        if len(artifacts) != 1:
            raise ValueError('project_cref must resolve to exactly one artifact')
        artifact = artifacts[0]
        base = Path(artifact['path']).resolve()
        path = base.joinpath(*safe_suffix(suffix)).resolve()
        path.relative_to(base)
        parts = artifact['cmeta_ref_parts']
        identity = '%s::%s/%s' % (parts['category_uid'], parts['artifact_uid'], suffix)
        return path, identity

    def workspace(self, ctx, identity, module, variant, create, flavor=''):
        params = dict(project=identity, module=module, variant=variant)
        if flavor:
            params['flavor'] = flavor
        digest = hashlib.sha256(json.dumps(params, sort_keys=True).encode('utf-8')).hexdigest()[:16]
        name = 'android-gradle-app--' + digest
        r = self.access(ctx, 'cache', 'find', arg1=name, con=False)
        if r.get('return', 1) == 16 or (r.get('return') == 0 and not r.get('artifacts')):
            if not create:
                raise ValueError('no successful build in cMeta cache; run the build action first')
            r = self.access(ctx, 'cache', 'create', arg1=name, tags=['android-gradle-app', 'apk'],
                            meta={'params': params}, con=False)
            if self.cm.catch_error(r, fail16=True):
                raise ValueError(r.get('error', 'could not create build workspace'))
            return Path(r['path'])
        if self.cm.catch_error(r, fail16=True):
            raise ValueError(r.get('error', 'could not find build workspace'))
        artifacts = r.get('artifacts', [])
        if len(artifacts) != 1 or artifacts[0].get('cmeta', {}).get('params') != params:
            raise ValueError('ambiguous or mismatched Android build cache entry: ' + name)
        return Path(artifacts[0]['path'])

    def command(self, ctx, args, cwd=None, env=None, capture=False, timeout=None):
        # cmd is a shell runner. Quote arguments, including SDK package semicolons on POSIX.
        if ctx['tasks']['global']['host']['os']['uname'] == 'windows':
            if any('"' in str(x) or '\n' in str(x) or '\r' in str(x) for x in args):
                raise ValueError('command arguments cannot contain quotes or newlines on Windows')
            cmd = ' '.join('"%s"' % x for x in args)
        else:
            cmd = ' '.join(shlex.quote(str(x)) for x in args)
        return self.access(ctx, 'task', 'run', arg1='cmd,c9ba0a88df394d7f',
                           cmd=cmd, chdir=str(cwd) if cwd else None,
                           env=env or {}, capture_output=capture, timeout=timeout,
                           fail_if_nonzero_return_code=False)

    def run(self, ctx: dict, action: str = 'build', project_cref: str = '', project_dir: str = '',
            module: str = 'app', variant: str = 'debug', package: str = '', activity: str = '',
            serial: str = '', apk: str = '', sdk_root: str = '', sdk_packages: str = '',
            launch: bool = False, timeout: int = 1200, workspace_dir: str = '', flavor: str = '',
            ndk: str = '', user_home: str = '', native_dir: str = ''):
        """Build with the project's Gradle wrapper, deploy an APK with adb install -r -t,
        or run an installed activity. Build outputs and a successful-build receipt live in
        a deletable cMeta cache entry per source project, module and variant. Deploy never
        uninstalls or clears application data; run does not build or install.

        project_cref: category::artifact[/subpath], resolved in the caller's cMeta home.
        project_dir: optional explicit source directory, overrides project_cref.
        sdk_packages: optional comma-separated sdkmanager package names (licenses must
            already be accepted; use sdkmanager --licenses interactively if needed).
        serial: explicit ADB target, else ANDROID_SERIAL, else the single connected device.
        apk: optional explicit APK for deploy, otherwise the last successful cached build.
        launch: also launch after deploy; run always launches. A deploy of the last build launches the application ID
            of its receipt when --package is not given.
        workspace_dir: optional explicit build workspace, used by the program template to
            put APK outputs in the normal program cache. Standalone tasks keep their cache.
        prepare: resolve the source and list build inputs, without setting up SDK/JDK/ADB.
        module: the application module, or ":" for a project whose root is the application.
        flavor: a product flavor of the variant (Vulkan: assembleVulkanDebug), for a project that declares flavors.
        ndk: an NDK version the build takes from cMeta (tool google.android-ndk, Google's zip) rather than from the
            SDK - android.ndkPath of every Android project; it must be the project's ndkVersion when it pins one.
        user_home: a folder for Gradle's own caches (GRADLE_USER_HOME, <user_home>/gradle) and the Android tools'
            settings and debug key (ANDROID_USER_HOME, <user_home>/android); by default the user's own, as before.
        native_dir: where the native (CMake, ndk-build) build files go - "file-cache" for a short folder of cMeta's
            file cache named after the build, or a folder; by default the project's own .cxx, as before. On Windows
            a deep project can make object paths too long for ninja: a short folder avoids it.
        """
        try:
            if action not in ('prepare', 'build', 'deploy', 'run') or variant not in ('debug', 'release'):
                raise ValueError('action must be prepare/build/deploy/run and variant debug/release')
            if module != ':' and not re.fullmatch(r'[A-Za-z0-9_-]+', module):
                raise ValueError('module must be a simple Gradle application module name, or ":" for the root project')
            if flavor and not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', flavor):
                raise ValueError('flavor must be the name of one product flavor, for example Vulkan')
            if ndk and not re.fullmatch(r'\d+(\.\d+)+', ndk):
                raise ValueError('ndk must be an NDK version, for example 23.2.8568313')
            if action == 'run' or (action == 'deploy' and launch):
                # a deploy of the last build may leave the package to its receipt (the build's own application ID:
                # a flavor changes it), checked below when the receipt is read
                if (package or action == 'run' or apk) and not valid_package(package):
                    raise ValueError('give the Android application ID with --package=<id>')
                if not re.fullmatch(r'\.?[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*', activity):
                    raise ValueError('give --activity=<activity class>, for example .MainActivity')
            if action in ('prepare', 'build') or (action == 'deploy' and not apk):
                source, identity = self.project(ctx, project_cref, project_dir)
                if not source.is_dir():
                    raise ValueError('source directory does not exist: ' + str(source))
                if action == 'prepare':
                    return {'return': 0, 'project_dir': str(source), 'source_files': source_inputs(source)}
                if workspace_dir:
                    workspace = Path(workspace_dir).expanduser().resolve()
                    if workspace == Path(workspace.anchor) or workspace == source:
                        raise ValueError('workspace_dir must be a separate build directory below a filesystem root')
                    if action == 'build': workspace.mkdir(parents=True, exist_ok=True)
                else:
                    workspace = self.workspace(ctx, identity, module, variant, action == 'build', flavor)
            else:
                source = workspace = None

            if action == 'build':
                lock = PathLock(str(workspace / 'build.lock'), logger=self.logger)
                lock.acquire(timeout=30)
                try:
                    return self.build(ctx, source, workspace, module, variant, sdk_root, sdk_packages, timeout,
                                      flavor, ndk, user_home, native_dir)
                finally:
                    lock.release()

            if action == 'deploy':
                if apk:
                    apk_path = Path(apk).expanduser().resolve()
                else:
                    receipt_path = workspace / 'build.json'
                    if not receipt_path.is_file():
                        raise ValueError('no successful APK build; run the build action first')
                    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
                    apk_path = Path(receipt['apk'])
                    apk_path.resolve().relative_to(workspace.resolve())
                    if launch and not package:
                        package = receipt.get('package') or ''
                        if not valid_package(package):
                            raise ValueError('the build names no application ID; give it with --package=<id>')
                    if not apk_path.is_file() or sha256(apk_path) != receipt['sha256']:
                        raise ValueError('cached APK is missing or changed; rebuild it before deploying')
                if not apk_path.is_file() or apk_path.suffix.lower() != '.apk':
                    raise ValueError('APK does not exist: ' + str(apk_path))

            adb = ctx['tasks']['global']['adb']['path']
            r = self.command(ctx, [adb, 'devices', '-l'], capture=True, timeout=30)
            if self.cm.catch_error(r, fail16=True): return r
            if r.get('returncode'):
                return self.cm.error('adb devices failed: ' + (r.get('stderr') or 'unknown error'))
            chosen = select_device(r.get('stdout', ''), serial or os.environ.get('ANDROID_SERIAL', ''))
            prefix = [adb, '-s', chosen]
            if action == 'deploy':
                r = self.command(ctx, prefix + ['install', '-r', '-t', str(apk_path)], capture=True, timeout=timeout)
                if self.cm.catch_error(r, fail16=True): return r
                output = (r.get('stdout') or '') + (r.get('stderr') or '')
                if ctx['control'].get('con'): print(output.strip())
                if r.get('returncode') or 'Success' not in output:
                    return self.cm.error('APK install failed (existing app and data were kept): ' + output.strip()
                                         + install_hint(output, chosen))
            if action == 'run' or launch:
                component = package + '/' + activity
                r = self.command(ctx, prefix + ['shell', 'am', 'start', '-W', '-n', component], capture=True, timeout=60)
                if self.cm.catch_error(r, fail16=True): return r
                output = (r.get('stdout') or '') + (r.get('stderr') or '')
                if ctx['control'].get('con'): print(output.strip())
                if r.get('returncode') or re.search(r'(^|\n)\s*(Error|Exception)', output):
                    hint = ''
                    if not re.search(r'(^|\n)\s*(Error|Exception)', output) and 'Status: ok' not in output:
                        # am start -W saw no start. A headset places a 2D app's window later (Meta Quest: the start
                        # is accepted, the wait ends without a result): the app's process on the device says
                        # whether it started
                        pid = self.command(ctx, prefix + ['shell', 'pidof', package], capture=True, timeout=30)
                        running = (pid.get('stdout') or '').split() if pid.get('return', 1) == 0 and not pid.get('returncode') else []
                        if running and all(x.isdigit() for x in running):
                            print(f'INFO: {package} runs on the device (process {" ".join(running)}); the device did '
                                  f'not confirm the start')
                            return {'return': 0, 'action': action, 'serial': chosen, 'started': 'unconfirmed',
                                    'apk': str(apk_path) if action == 'deploy' else None}
                        # nothing runs: a dialog of the device (USB debugging, a headset's system dialog) holds
                        # launches back; the app is installed
                        hint = (' - the device did not report the start; a dialog on it may hold launches back: '
                                'close it and run again, or start the app on the device')
                    return self.cm.error('activity launch failed: ' + output.strip() + hint)
            return {'return': 0, 'action': action, 'serial': chosen,
                    'apk': str(apk_path) if action == 'deploy' else None}
        except (OSError, ValueError, KeyError, TimeoutError) as exc:
            return self.cm.error(str(exc))

    def build(self, ctx, source, workspace, module, variant, sdk_root, sdk_packages, timeout,
              flavor='', ndk='', user_home='', native_dir=''):
        windows = ctx['tasks']['global']['host']['os']['uname'] == 'windows'
        wrapper = source / ('gradlew.bat' if windows else 'gradlew')
        if not wrapper.is_file() or not (source / 'gradle/wrapper/gradle-wrapper.jar').is_file():
            raise ValueError('source must contain the Gradle wrapper script and jar')
        sdk = ctx['tasks']['global']['google-android-sdk-command-line-tools']
        root = Path(sdk_root or sdk['path_home']).expanduser().resolve()
        if not root.is_dir():
            raise ValueError('Android SDK root does not exist: ' + str(root))
        jdk = ctx['tasks']['global']['openjdk']
        java_home = str(Path(jdk['path_bin']).parent)
        env = {'JAVA_HOME': java_home, 'ANDROID_HOME': str(root), 'ANDROID_SDK_ROOT': str(root)}
        if user_home:
            home = Path(user_home).expanduser().resolve()
            (home / 'gradle').mkdir(parents=True, exist_ok=True)
            (home / 'android').mkdir(parents=True, exist_ok=True)
            env.update({'GRADLE_USER_HOME': str(home / 'gradle'), 'ANDROID_USER_HOME': str(home / 'android')})
        ndk_path = ''
        if ndk:
            ndk_path = (ctx['tasks']['global'].get('google-android-ndk') or {}).get('path_home') or ''
            if not ndk_path or not Path(ndk_path).is_dir():
                raise ValueError('NDK %s is not set up (tool google.android-ndk)' % ndk)
        native = ''
        if native_dir == 'file-cache':
            native = native_folder(ctx['tasks']['global'].get('init', {}).get('file_cache'), workspace)
        elif native_dir:
            native = Path(native_dir).expanduser().resolve()
            if native == Path(native.anchor):
                raise ValueError('native_dir must be a folder below a filesystem root')
        if native:
            native.mkdir(parents=True, exist_ok=True)
            if ctx['control'].get('con'):
                print('Native build files: ' + str(native))
        # local.properties is Android Studio's generated machine-local SDK pointer. Keep other entries.
        properties = source / 'local.properties'
        old = properties.read_text(encoding='utf-8') if properties.exists() else ''
        lines = [line for line in old.splitlines() if not re.match(r'^\s*sdk\.dir\s*[=:]', line)]
        lines.append('sdk.dir=' + str(root).replace('\\', '/').replace(':', '\\:'))
        text = '\n'.join(lines) + '\n'
        if text != old:
            properties.write_bytes(text.encode('utf-8'))
        if sdk_packages:
            packages = [x.strip() for x in sdk_packages.split(',') if x.strip()]
            sdk_home = Path(sdk['path']).parent.parent
            classpath = sdk_home / 'lib/sdkmanager-classpath.jar'
            # Google's newer .bat enables delayed expansion, corrupting JDK paths containing !.
            # Use its Java entry point when available; retain the launcher for other layouts.
            java = Path(java_home) / 'bin' / ('java.exe' if windows else 'java')
            manager = [str(java), '-Dcom.android.sdklib.toolsdir=' + str(sdk_home),
                       '-classpath', str(classpath), 'com.android.sdklib.tool.sdkmanager.SdkManagerCli'] \
                      if windows and classpath.is_file() else [sdk['path']]
            r = self.command(ctx, manager + ['--sdk_root=' + str(root)] + packages,
                             source, env, timeout=timeout)
            if self.cm.catch_error(r, fail16=True): return r
            if r.get('returncode'):
                return self.cm.error('sdkmanager failed; accept SDK licenses with sdkmanager --licenses and retry' +
                                     licence_hint(root))
        # Move every Gradle module's generated files out of the source tree, including copied old outputs.
        outputs = workspace / 'outputs'
        init = workspace / 'cmeta-build.gradle'
        init.write_bytes(init_script(outputs, ndk_path, native).encode('utf-8'))
        receipt = workspace / 'build.json'
        # A failed newer build must never leave a deployable receipt for an older APK.
        if receipt.exists(): receipt.unlink()
        args = [str(wrapper)] if windows else ['sh', str(wrapper)]
        args += ['--no-daemon', '--console=plain', '--stacktrace',
                 '--project-cache-dir', str(workspace / 'gradle-cache'), '--init-script', str(init),
                 gradle_task(module, flavor, variant)]
        r = self.command(ctx, args, source, env, timeout=timeout)
        if self.cm.catch_error(r, fail16=True): return r
        if r.get('returncode'):
            return self.cm.error('Gradle APK build failed; see the Gradle output above' +
                                 long_path_hint(source, windows, native) + licence_hint(root))
        output_dir = apk_output_dir(outputs, module, flavor, variant)
        metadata_path = output_dir / 'output-metadata.json'
        if not metadata_path.is_file():
            raise ValueError('Gradle did not produce APK metadata: ' + str(metadata_path))
        metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
        elements = metadata.get('elements', [])
        if len(elements) != 1:
            raise ValueError('this prototype requires one APK; split APK installation is not supported')
        apk = (output_dir / elements[0]['outputFile']).resolve()
        apk.relative_to(workspace.resolve())
        if not apk.is_file():
            raise ValueError('built APK is missing: ' + str(apk))
        info = {'apk': str(apk), 'sha256': sha256(apk), 'project_dir': str(source),
                'module': module, 'variant': variant, 'flavor': flavor or None, 'ndk': ndk or None,
                'native_dir': str(native) if native else None,
                'package': metadata.get('applicationId'),
                'version_name': elements[0].get('versionName'), 'version_code': elements[0].get('versionCode'),
                'java_home': java_home, 'jdk_version': jdk.get('version'), 'sdk_root': str(root)}
        receipt.write_bytes((json.dumps(info, indent=2) + '\n').encode('utf-8'))
        if ctx['control'].get('con'):
            print('APK: ' + str(apk))
            print('Version: %s (%s)' % (info['version_name'], info['version_code']))
        return dict(info, **{'return': 0, 'workspace': str(workspace)})
