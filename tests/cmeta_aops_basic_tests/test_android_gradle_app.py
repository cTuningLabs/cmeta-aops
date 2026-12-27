"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Offline guards for Android APK deployment and relocated Gradle builds.
"""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def load(relative, base_import, base):
    path = ROOT / relative
    source = path.read_text(encoding='utf-8').replace(base_import, 'class %s: pass' % base)
    namespace = {'__file__': str(path), '__name__': 'android_test'}
    exec(compile(source, str(path), 'exec'), namespace)
    return namespace


@pytest.fixture(scope='module')
def app():
    return load('task/android-gradle-app/api_v1.py',
                'from task_c36be4b9314a45e0.api.ctask import InitCTask', 'InitCTask')


def instance(app):
    task = app['CTask'].__new__(app['CTask'])
    task.cm = SimpleNamespace(error=lambda msg: {'return': 1, 'error': msg},
                              catch_error=lambda r, **kw: r.get('return', 0) != 0)
    task.logger = None
    return task


def test_single_authorized_device_and_explicit_selection(app):
    output = 'List of devices attached\none device product:tablet\n'
    assert app['select_device'](output) == 'one'
    output += 'two device product:phone\n'
    assert app['select_device'](output, 'two') == 'two'
    with pytest.raises(ValueError, match='--serial'):
        app['select_device'](output)


@pytest.mark.parametrize('state', ['unauthorized', 'offline'])
def test_never_select_unavailable_device(app, state):
    with pytest.raises(ValueError, match='authorize USB debugging'):
        app['select_device']('tablet ' + state, 'tablet')


def test_no_device(app):
    with pytest.raises(ValueError, match='no devices'):
        app['select_device']('List of devices attached\n')


def test_shell_arguments_are_quoted_for_sdk_ids_and_paths(app):
    task = instance(app)
    calls = []
    task.access = lambda *args, **kw: calls.append(kw) or {'return': 0}
    posix = {'tasks': {'global': {'host': {'os': {'uname': 'linux'}}}}}
    task.command(posix, ['/some path/sdkmanager', 'platforms;android-35'])
    assert "'platforms;android-35'" in calls[-1]['cmd']
    assert "'/some path/sdkmanager'" in calls[-1]['cmd']
    windows = {'tasks': {'global': {'host': {'os': {'uname': 'windows'}}}}}
    task.command(windows, ['D:/!repos/java.exe', 'platforms;android-35'])
    assert calls[-1]['cmd'] == '"D:/!repos/java.exe" "platforms;android-35"'


@pytest.mark.parametrize('suffix', ['../other', '/outside', 'a/../../b', 'C:/absolute', 'a\\..\\b'])
def test_cref_subpaths_cannot_escape_artifact(app, suffix):
    with pytest.raises(ValueError):
        app['safe_suffix'](suffix)


def test_tampered_apk_cannot_reach_adb(app, tmp_path):
    apk = tmp_path / 'app.apk'
    apk.write_bytes(b'changed')
    (tmp_path / 'build.json').write_text(json.dumps({'apk': str(apk), 'sha256': 'wrong'}))
    task = instance(app)
    task.project = lambda *args: (tmp_path, 'project')
    task.workspace = lambda *args: tmp_path
    task.command = lambda *args, **kwargs: pytest.fail('ADB must not be called for a changed APK')
    r = task.run({'control': {}, 'tasks': {'global': {}}}, action='deploy', project_dir=str(tmp_path))
    assert r['return'] != 0 and 'changed' in r['error']


def test_failed_build_invalidates_previous_receipt_and_uses_separate_outputs(app, tmp_path):
    source, workspace, sdk = (tmp_path / n for n in ('source', 'cache', 'sdk'))
    for p in (source / 'gradle/wrapper', workspace, sdk):
        p.mkdir(parents=True)
    (source / 'gradlew.bat').write_text('wrapper')
    (source / 'gradle/wrapper/gradle-wrapper.jar').write_bytes(b'jar')
    (source / 'local.properties').write_text('other.setting=kept\nsdk.dir=C:/old/location\n')
    receipt = workspace / 'build.json'
    receipt.write_text('{"apk":"old"}')
    task = instance(app)
    commands = []
    def fail(args_ctx, args, *misc, **kw):
        commands.append(args)
        return {'return': 0, 'returncode': 1}
    task.command = fail
    ctx = {'control': {}, 'tasks': {'global': {'host': {'os': {'uname': 'windows'}},
           'openjdk': {'path_bin': str(tmp_path / 'jdk/bin')},
           'google-android-sdk-command-line-tools': {'path_home': str(sdk), 'path': str(sdk / 'sdkmanager.bat')}}}}
    r = task.build(ctx, source, workspace, 'app', 'debug', '', '', 1200)
    assert r['return'] != 0 and not receipt.exists()
    assert '--init-script' in commands[0] and '--project-cache-dir' in commands[0]
    assert 'other.setting=kept' in (source / 'local.properties').read_text()
    assert 'C:/old/location' not in (source / 'local.properties').read_text()
    assert 'p.layout.buildDirectory.set' in (workspace / 'cmeta-build.gradle').read_text()


def test_sdk_package_ids_keep_their_semicolons_and_bypass_windows_launcher(app, tmp_path):
    source, workspace, sdk = (tmp_path / n for n in ('source', 'cache', 'sdk'))
    for p in (source / 'gradle/wrapper', workspace, sdk / 'cmdline-tools/latest/lib'):
        p.mkdir(parents=True)
    (source / 'gradlew.bat').write_text('wrapper')
    (source / 'gradle/wrapper/gradle-wrapper.jar').write_bytes(b'jar')
    (sdk / 'cmdline-tools/latest/lib/sdkmanager-classpath.jar').write_bytes(b'jar')
    task = instance(app)
    commands = []
    def fail(args_ctx, args, *misc, **kw):
        commands.append(args)
        return {'return': 0, 'returncode': 1}
    task.command = fail
    ctx = {'control': {}, 'tasks': {'global': {'host': {'os': {'uname': 'windows'}},
           'openjdk': {'path_bin': str(tmp_path / 'jdk/bin')},
           'google-android-sdk-command-line-tools': {'path_home': str(sdk),
               'path': str(sdk / 'cmdline-tools/latest/bin/sdkmanager.bat')}}}}
    r = task.build(ctx, source, workspace, 'app', 'debug', '', 'platforms;android-35,build-tools;35.0.0', 1200)
    assert r['return'] != 0
    assert commands[0][-2:] == ['platforms;android-35', 'build-tools;35.0.0']
    assert commands[0][0].endswith('java.exe')
    assert 'com.android.sdklib.tool.sdkmanager.SdkManagerCli' in commands[0]


def test_sdk_package_revision_and_legacy_fallback(tmp_path):
    sdk = load('tool/google.android-sdk.command-line-tools/api_v1.py',
               'from tool_c393ba5c6fa14f66.api.ctool import InitCTool', 'InitCTool')
    tool = sdk['CTool'].__new__(sdk['CTool'])
    binary = tmp_path / 'cmdline-tools/latest/bin/sdkmanager.bat'
    binary.parent.mkdir(parents=True)
    properties = binary.parent.parent / 'source.properties'
    properties.write_text('Pkg.Revision=20.0\n')
    assert tool.detect_versions({}, [str(binary)])['found_paths_with_versions'][str(binary)]['output'] == '20.0'
    properties.unlink()
    assert 'found_paths_with_versions' not in tool.detect_versions({}, [str(binary)])
    desc = yaml.safe_load((ROOT / 'tool/google.android-sdk.command-line-tools/_desc.yaml').read_text())
    import re
    pattern = desc['match_version'][0]['regex']
    assert re.search(pattern, '20.0\n')
    assert not re.search(pattern, 'Java version 17 or higher is required.\n')


def test_android_source_inputs_include_resources_and_gradle_but_skip_copied_outputs(app, tmp_path):
    for relative in ('app/src/main/AndroidManifest.xml', 'app/src/main/res/values/strings.xml',
                     'app/src/main/res/drawable/icon.png', 'app/build.gradle.kts',
                     'gradle/wrapper/gradle-wrapper.properties', 'keystore.properties',
                     'app/build/old.apk', '.gradle/copied-state', '.idea/workspace.xml'):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'input')
    files = app['source_inputs'](tmp_path)
    assert 'app/src/main/res/values/strings.xml' in files
    assert 'app/src/main/res/drawable/icon.png' in files
    assert 'app/build.gradle.kts' in files
    assert 'gradle/wrapper/gradle-wrapper.properties' in files
    assert 'app/build/old.apk' not in files
    assert '.gradle/copied-state' not in files
    assert '.idea/workspace.xml' not in files


def test_prepare_does_not_create_workspace_or_contact_device(app, tmp_path):
    task = instance(app)
    (tmp_path / 'AndroidManifest.xml').write_text('<manifest/>')
    task.workspace = lambda *args: pytest.fail('prepare must not create a build cache')
    task.command = lambda *args, **kw: pytest.fail('prepare must not contact a device')
    r = task.run({'control': {}, 'tasks': {'global': {}}}, action='prepare', project_dir=str(tmp_path))
    assert r['return'] == 0 and r['source_files'] == ['AndroidManifest.xml']


def test_program_hooks_publish_resolved_sources_and_apk_without_absolute_recipe_paths(tmp_path):
    ns = load('category/program/api/common_android_gradle.py',
              'from .cprogram import InitCProgram', 'InitCProgram')
    hook = ns['InitAndroidGradleProgram'].__new__(ns['InitAndroidGradleProgram'])
    calls = []
    def access(params):
        calls.append(params)
        return {'return': 0, 'project_dir': str(tmp_path), 'source_files': ['AndroidManifest.xml']}
    hook.cm = SimpleNamespace(access=access, catch_error=lambda r, **kw: r['return'] != 0)
    local = {'android_project_cref': 'project::example/src',
             'selected-program': {'artifact': {'cmeta': {'uses_categories': {'task': 'task,cat-uid'},
                 'uses_artifacts': {'task::android-gradle-app': 'android-gradle-app,task-uid'}}}}}
    ctx = {'tasks': {'local': local}}
    desc = {'local_vars': {'src_file_names': []}}
    assert hook.customize_android_project(ctx, desc, {})['return'] == 0
    assert calls[0]['category'] == 'task,cat-uid' and calls[0]['action'] == 'prepare'
    assert local['src_dir'] == str(tmp_path)
    assert desc['local_vars']['src_file_names'] == ['AndroidManifest.xml']
    local['android-gradle-build'] = {'apk': str(tmp_path / 'app.apk'), 'sha256': 'digest'}
    assert hook.finish_android_compile(ctx)['return'] == 0
    assert local['target_path_exe'] == str(tmp_path / 'app.apk')


def test_android_app_target_needs_no_device_or_sdk(cm):
    ctx = {}
    r = cm.access({'category': 'task', 'command': 'run', 'arg1': 'target',
                   'compute': 'android-app', 'ctx': ctx, 'con': False, 'quiet': True})
    assert r['return'] == 0, r.get('error')
    assert r['compute'] == ['android-app']
    global_ctx = ctx['tasks']['global']
    assert 'target--android-app' in global_ctx
    assert 'adb' not in global_ctx and 'openjdk' not in global_ctx
    assert 'google-android-sdk-command-line-tools' not in global_ctx


def test_program_template_inheritance_and_launch_variant(cm):
    r = cm.access({'category': 'program', 'command': 'create', 'arg1': 'test-android-app-template',
                   'meta': {'constraints': {'supported_compute': ['android-app']},
                            'uses_categories': {'task': 'task,c36be4b9314a45e0'},
                            'uses_artifacts': {'task::android-gradle-app': 'android-gradle-app,175185dd757f45e1'}},
                   'con': False})
    assert r['return'] == 0, r.get('error')
    root = Path(r['path'])
    (root / '_desc.yaml').write_text('inherits: ["template-android-gradle-app,7c64f1611d5c4353"]\n')
    (root / 'api_v1.py').write_text(
        'from program_22788f3c30d04e6d.api.common_android_gradle import InitAndroidGradleProgram\n'
        'class CProgram(InitAndroidGradleProgram):\n'
        '    def __init__(self, *args, **kwargs):\n'
        '        super().__init__(*args, module_file_path=__file__, **kwargs)\n')
    r = cm.access({'category': 'task', 'command': 'run', 'arg1': 'select-program',
                   'name': 'test-android-app-template', 'compute': 'android-app', 'cmd': 'launch',
                   'con': False, 'quiet': True})
    assert r['return'] == 0, r.get('error')
    desc = r['add_to_local']['selected-program']['loaded_files']['_desc']['data']
    assert desc['params']['compute'] == 'android-app'
    assert desc['compile']['skip'] is True
    assert desc['run']['uses'][0]['action'] == 'run'


def test_a_program_that_inherits_nothing_gets_its_command_updates(cm):
    # 2026-12-25: updates_cmd was read only after an inheritance - --cmd=launch of a program without "inherits" (a Godot
    # export, a published APK) installed the APK again (a refused update when the key had changed) instead of starting it
    r = cm.access({'category': 'program', 'command': 'create', 'arg1': 'test-app-without-inherits',
                   'meta': {'constraints': {'supported_compute': ['android-app']}}, 'con': False})
    assert r['return'] == 0, r.get('error')
    root = Path(r['path'])
    (root / '_desc.yaml').write_text(
        'run:\n'
        '  uses:\n'
        '    - task: android-gradle-app,175185dd757f45e1\n'
        '      action: deploy\n'
        '      launch: true\n'
        'updates_cmd_keys: [run, launch]\n'
        'updates_cmd:\n'
        '  run: {}\n'
        '  launch:\n'
        '    compile: {skip: true}\n'
        '    run:\n'
        '      uses:\n'
        '        - match: {task: "android-gradle-app,175185dd757f45e1"}\n'
        '          update: {action: run, launch: false}\n')
    for cmd, action, launch in (('launch', 'run', False), ('run', 'deploy', True)):
        r = cm.access({'category': 'task', 'command': 'run', 'arg1': 'select-program',
                       'name': 'test-app-without-inherits', 'cmd': cmd, 'con': False, 'quiet': True})
        assert r['return'] == 0, r.get('error')
        desc = r['add_to_local']['selected-program']['loaded_files']['_desc']['data']
        assert (desc['run']['uses'][0]['action'], desc['run']['uses'][0]['launch']) == (action, launch), cmd
    assert desc.get('compile', {}).get('skip') is not True       # the plain run compiles as before


###################################################################################################
# A project whose root is the application, a product flavor, an NDK of cMeta's, a user home of its own (2026-12-25:
# Khronos's hello_xr - a root project with the flavors Vulkan and OpenGLES and NDK 23.2.8568313 pinned)

@pytest.mark.parametrize('module, flavor, variant, task', [
    ('app', '', 'debug', ':app:assembleDebug'),
    (':', 'Vulkan', 'debug', ':assembleVulkanDebug'),
    (':', '', 'release', ':assembleRelease'),
    ('app', 'openGLES', 'release', ':app:assembleOpenGLESRelease'),
])
def test_the_gradle_task_of_a_variant(app, module, flavor, variant, task):
    assert app['gradle_task'](module, flavor, variant) == task


def test_the_apk_folder_of_a_root_project_and_a_flavor(app, tmp_path):
    outputs = tmp_path / 'outputs'
    assert app['apk_output_dir'](outputs, 'app', '', 'debug') == outputs / 'app/outputs/apk/debug'
    assert app['apk_output_dir'](outputs, ':', 'Vulkan', 'debug') == outputs / '_root/outputs/apk/Vulkan/debug'
    found = outputs / '_root/outputs/apk/vulkan/debug'          # declared "vulkan", asked "Vulkan"
    found.mkdir(parents=True)
    (found / 'output-metadata.json').write_text('{}')

    # the folder Gradle wrote, under either spelling: a volume that does not tell capitals apart (macOS's APFS by
    # default, NTFS) finds ".../Vulkan/debug" itself, and a POSIX path keeps the capitals it was asked with
    got = app['apk_output_dir'](outputs, ':', 'Vulkan', 'debug')
    assert got.is_dir() and os.path.samefile(got, found), got
    assert app['apk_output_dir'](outputs, ':', 'OpenGLES', 'debug') == outputs / '_root/outputs/apk/OpenGLES/debug'


def test_the_init_script_names_the_ndk_only_when_asked(app, tmp_path):
    plain = app['init_script'](tmp_path / 'out')
    assert 'p.layout.buildDirectory.set' in plain and 'ndkPath' not in plain
    script = app['init_script'](tmp_path / 'out', r'C:\cache\ndk\23.2.8568313')
    assert 'p.plugins.withId(id) {\n            p.android.ndkPath = "C:/cache/ndk/23.2.8568313"\n        }' in script
    assert '"com.android.application", "com.android.library"' in script and script.count('{') == script.count('}')
    assert 'buildStagingDirectory' not in script


def test_the_init_script_moves_the_native_build_files_only_when_asked(app, tmp_path):
    script = app['init_script'](tmp_path / 'out', '', r'C:\fc\android-native\0123456789ab')
    assert 'ndkPath' not in script and script.count('{') == script.count('}')
    for kind in ('cmake', 'ndkBuild'):
        assert ('p.android.externalNativeBuild.%s.buildStagingDirectory = '
                'new File("C:/fc/android-native/0123456789ab", relative)' % kind) in script
    both = app['init_script'](tmp_path / 'out', '/opt/ndk', '/fc/native')
    assert both.count('p.plugins.withId(id) {') == 1 and 'p.android.ndkPath = "/opt/ndk"' in both


def test_the_native_folder_in_the_file_cache(app, tmp_path, monkeypatch):
    import sys
    import types
    with pytest.raises(ValueError, match='needs a file cache'):
        app['native_folder']('', tmp_path / 'workspace')
    asked = []

    def file_cache_folder(places, sub_folder=''):
        asked.append((places, sub_folder))
        return {'return': 0, 'path': str(tmp_path / 'fc'), 'away': {}, 'note': ''}
    stub = types.ModuleType('task_c36be4b9314a45e0.api.ctask')
    stub.file_cache_folder = file_cache_folder
    monkeypatch.setitem(sys.modules, 'task_c36be4b9314a45e0.api.ctask', stub)
    first = app['native_folder']('x:\\fc;d:\\fc', tmp_path / 'workspace')
    assert first.parent == tmp_path / 'fc' / 'android-native' and len(first.name) == 12
    assert app['native_folder']('x:\\fc', tmp_path / 'workspace') == first
    assert app['native_folder']('x:\\fc', tmp_path / 'another') != first
    assert asked[0] == ('x:\\fc;d:\\fc', 'android-native')
    stub.file_cache_folder = lambda places, sub_folder='': {'return': 1, 'error': 'no place of the file cache'}
    with pytest.raises(ValueError, match='no place of the file cache'):
        app['native_folder']('x:\\fc', tmp_path / 'workspace')


def test_a_failed_native_build_on_windows_names_the_word(app, tmp_path):
    assert app['long_path_hint'](tmp_path, True, '') == ''
    (tmp_path / '.cxx').mkdir()
    assert '--native_dir=file-cache' in app['long_path_hint'](tmp_path, True, '')
    assert app['long_path_hint'](tmp_path, False, '') == ''
    assert app['long_path_hint'](tmp_path, True, tmp_path / 'native') == ''


@pytest.mark.parametrize('words, message', [
    ({'module': '::app'}, 'module must be'),
    ({'flavor': 'Vulkan Debug'}, 'flavor must be'),
    ({'flavor': '1st'}, 'flavor must be'),
    ({'ndk': 'r23c'}, 'ndk must be an NDK version'),
])
def test_the_new_words_are_checked(app, tmp_path, words, message):
    r = instance(app).run({'control': {}}, action='prepare', project_dir=str(tmp_path), **words)
    assert r['return'] == 1 and message in r['error']


def test_a_root_project_and_a_flavor_can_be_prepared(app, tmp_path):
    (tmp_path / 'build.gradle').write_text('plugins {}')
    r = instance(app).run({'control': {}}, action='prepare', project_dir=str(tmp_path), module=':', flavor='Vulkan',
                          ndk='23.2.8568313')
    assert r['return'] == 0 and r['source_files'] == ['build.gradle']


def build_ctx(tmp_path, sdk, ndk_home=None):
    g = {'host': {'os': {'uname': 'linux'}}, 'openjdk': {'path_bin': str(tmp_path / 'jdk/bin')},
         'google-android-sdk-command-line-tools': {'path_home': str(sdk), 'path': str(sdk / 'sdkmanager')}}
    if ndk_home:
        g['google-android-ndk'] = {'path_home': str(ndk_home)}
    return {'control': {}, 'tasks': {'global': g}}


def test_a_flavored_root_build_with_an_ndk_and_a_user_home(app, tmp_path):
    source, workspace, sdk, ndk, home = (tmp_path / n for n in ('source', 'cache', 'sdk', 'ndk', 'home'))
    for x in (source / 'gradle/wrapper', workspace, sdk, ndk):
        x.mkdir(parents=True)
    (source / 'gradlew').write_text('wrapper')
    (source / 'gradle/wrapper/gradle-wrapper.jar').write_bytes(b'jar')
    apk_dir = workspace / 'outputs/_root/outputs/apk/Vulkan/debug'
    task = instance(app)
    calls = []

    def gradle(args_ctx, args, cwd=None, env=None, **kw):
        calls.append((args, env))
        apk_dir.mkdir(parents=True, exist_ok=True)
        (apk_dir / 'hello_xr-Vulkan-debug.apk').write_bytes(b'apk')
        (apk_dir / 'output-metadata.json').write_text(json.dumps({'applicationId': 'org.khronos.openxr.hello_xr.vulkan',
            'elements': [{'outputFile': 'hello_xr-Vulkan-debug.apk', 'versionName': '1.1.65', 'versionCode': 1}]}))
        return {'return': 0, 'returncode': 0}
    task.command = gradle
    r = task.build(build_ctx(tmp_path, sdk, ndk), source, workspace, ':', 'debug', '', '', 1200,
                   'Vulkan', '23.2.8568313', str(home))
    assert r['return'] == 0, r
    args, env = calls[0]
    assert args[-1] == ':assembleVulkanDebug' and args[:2] == ['sh', str(source / 'gradlew')]
    assert env['GRADLE_USER_HOME'] == str((home / 'gradle').resolve()) and (home / 'gradle').is_dir()
    assert env['ANDROID_USER_HOME'] == str((home / 'android').resolve()) and (home / 'android').is_dir()
    assert 'p.android.ndkPath = "%s"' % str(ndk).replace('\\', '/') in (workspace / 'cmeta-build.gradle').read_text()
    receipt = json.loads((workspace / 'build.json').read_text())
    assert receipt['package'] == 'org.khronos.openxr.hello_xr.vulkan' and receipt['flavor'] == 'Vulkan'
    assert receipt['ndk'] == '23.2.8568313' and r['apk'].endswith('hello_xr-Vulkan-debug.apk')
    assert receipt['native_dir'] is None and 'buildStagingDirectory' not in (workspace / 'cmeta-build.gradle').read_text()

    # the native build files in a folder given
    native = tmp_path / 'native'
    r = task.build(build_ctx(tmp_path, sdk, ndk), source, workspace, ':', 'debug', '', '', 1200,
                   'Vulkan', '23.2.8568313', str(home), str(native))
    assert r['return'] == 0, r
    assert native.is_dir()
    assert json.loads((workspace / 'build.json').read_text())['native_dir'] == str(native.resolve())
    assert ('buildStagingDirectory = new File("%s", relative)' % str(native.resolve()).replace('\\', '/')
            in (workspace / 'cmeta-build.gradle').read_text())


def test_a_build_of_before_sets_no_user_home_or_ndk(app, tmp_path):
    source, workspace, sdk = (tmp_path / n for n in ('source', 'cache', 'sdk'))
    for x in (source / 'gradle/wrapper', workspace, sdk):
        x.mkdir(parents=True)
    (source / 'gradlew').write_text('wrapper')
    (source / 'gradle/wrapper/gradle-wrapper.jar').write_bytes(b'jar')
    task = instance(app)
    calls = []
    task.command = lambda c, args, cwd=None, env=None, **kw: calls.append((args, env)) or {'return': 0, 'returncode': 1}
    r = task.build(build_ctx(tmp_path, sdk), source, workspace, 'app', 'debug', '', '', 1200)
    assert r['return'] != 0 and calls[0][0][-1] == ':app:assembleDebug'
    assert set(calls[0][1]) == {'JAVA_HOME', 'ANDROID_HOME', 'ANDROID_SDK_ROOT'}
    assert 'ndkPath' not in (workspace / 'cmeta-build.gradle').read_text()

    # an NDK asked that was not set up is an error before Gradle runs
    calls.clear()
    with pytest.raises(ValueError, match='NDK 23.2.8568313 is not set up'):
        task.build(build_ctx(tmp_path, sdk), source, workspace, ':', 'debug', '', '', 1200, 'Vulkan', '23.2.8568313')
    assert calls == []


def test_the_workspace_names_a_flavor_only_when_given(app):
    task = instance(app)
    made = []

    def access(ctx, category, command, **params):
        if command == 'find':
            return {'return': 16}
        made.append(params['meta']['params'])
        return {'return': 0, 'path': '/tmp/x'}
    task.access = access
    task.workspace({}, 'id', 'app', 'debug', True)
    task.workspace({}, 'id', ':', 'debug', True, 'Vulkan')
    assert made == [{'project': 'id', 'module': 'app', 'variant': 'debug'},
                    {'project': 'id', 'module': ':', 'variant': 'debug', 'flavor': 'Vulkan'}]


def test_a_launch_the_device_holds_back_says_so(app, tmp_path):
    task = instance(app)
    answers = iter([{'return': 0, 'returncode': 0, 'stdout': 'List of devices attached\nhs device product:x\n'},
                    {'return': 0, 'returncode': 1, 'stdout': 'Starting: Intent { cmp=org.x/.A }\n'}])
    task.command = lambda *a, **kw: next(answers, {'return': 0, 'returncode': 1, 'stdout': ''})
    ctx = {'control': {}, 'tasks': {'global': {'adb': {'path': 'adb'}}}}
    r = task.run(ctx, action='run', package='org.x', activity='.A')
    assert r['return'] == 1 and 'a dialog on it may hold launches back' in r['error']


def test_a_start_the_device_did_not_confirm_is_one_when_the_app_runs(app, capsys):
    """A headset accepts the start of a 2D app and places its window later: am start -W ends without a result, and the
    app's process says it started (seen on a Meta Quest 2, 2026-12-25)."""
    task = instance(app)
    calls = []
    answers = iter([{'return': 0, 'returncode': 0, 'stdout': 'List of devices attached\nhs device product:x\n'},
                    {'return': 0, 'returncode': 1, 'stdout': 'Starting: Intent { cmp=org.x/.A }\n'},
                    {'return': 0, 'returncode': 0, 'stdout': '12345\n'}])

    def adb(c, args, **kw):
        calls.append(args)
        return next(answers)
    task.command = adb
    ctx = {'control': {}, 'tasks': {'global': {'adb': {'path': 'adb'}}}}
    r = task.run(ctx, action='run', package='org.x', activity='.A')
    assert r['return'] == 0 and r['started'] == 'unconfirmed', r
    assert calls[-1][-3:] == ['shell', 'pidof', 'org.x']
    assert 'org.x runs on the device (process 12345)' in capsys.readouterr().out



def test_a_deploy_of_the_last_build_launches_the_package_of_its_receipt(app, tmp_path):
    workspace = tmp_path / 'cache'
    apk = workspace / 'outputs/_root/outputs/apk/OpenGLES/debug/hello_xr-OpenGLES-debug.apk'
    apk.parent.mkdir(parents=True)
    apk.write_bytes(b'apk')
    receipt = {'apk': str(apk), 'sha256': app['sha256'](apk), 'package': 'org.example.hello.opengles'}
    (workspace / 'build.json').write_text(json.dumps(receipt))
    task = instance(app)
    calls = []

    def adb(c, args, **kw):
        calls.append(args)
        if 'devices' in args:
            return {'return': 0, 'returncode': 0, 'stdout': 'List of devices attached\nhs device product:x\n'}
        return {'return': 0, 'returncode': 0, 'stdout': 'Success\nStatus: ok\n'}
    task.command = adb
    ctx = {'control': {}, 'tasks': {'global': {'adb': {'path': 'adb'}}}}
    r = task.run(ctx, action='deploy', launch=True, project_dir=str(tmp_path), workspace_dir=str(workspace),
                 activity='android.app.NativeActivity')
    assert r['return'] == 0, r
    assert calls[-1][-1] == 'org.example.hello.opengles/android.app.NativeActivity'

    # a package given wins over the receipt's; a receipt without one asks for it
    calls.clear()
    r = task.run(ctx, action='deploy', launch=True, project_dir=str(tmp_path), workspace_dir=str(workspace),
                 package='org.example.other', activity='.A')
    assert r['return'] == 0 and calls[-1][-1] == 'org.example.other/.A'
    (workspace / 'build.json').write_text(json.dumps(dict(receipt, package=None)))
    r = task.run(ctx, action='deploy', launch=True, project_dir=str(tmp_path), workspace_dir=str(workspace),
                 activity='.A')
    assert r['return'] == 1 and 'names no application ID' in r['error']

    # run (no receipt) and a deploy of an APK given still need --package
    for words in ({'action': 'run'}, {'action': 'deploy', 'launch': True, 'apk': str(apk)}):
        r = task.run(ctx, activity='.A', **words)
        assert r['return'] == 1 and '--package=<id>' in r['error']


def test_a_failed_build_on_an_sdk_without_licences_names_the_word(app, tmp_path):
    assert 'accept_eula=yes' in app['licence_hint'](tmp_path) and str(tmp_path) in app['licence_hint'](tmp_path)
    (tmp_path / 'licenses').mkdir()
    (tmp_path / 'licenses' / 'android-sdk-license').write_text('\n0123abcd')
    assert app['licence_hint'](tmp_path) == ''


def test_a_refused_update_says_how_to_go_on(app):
    out = ('Performing Streamed Install\nadb.exe: failed to install x.apk: Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: '
           'Existing package org.example.made_up signatures do not match newer version; ignoring!]')
    hint = app['install_hint'](out, 'SERIAL0')
    assert 'cx tool run adb -- -s SERIAL0 uninstall org.example.made_up' in hint and '--cmd=launch' in hint
    assert app['install_hint']('Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]', 'SERIAL0') == ''
