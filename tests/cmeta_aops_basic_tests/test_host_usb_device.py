"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

A host of type usb (a development board, a debug probe, an accelerator stick on a machine's USB): what the host
category reads from the USB listing of the machine it is plugged into - Windows, Linux and macOS - for its status
and its probe, how it finds the parent that holds a device that moves, and that it runs no command. Every serial
number, name and listing here is made up.
"""

import base64
import importlib.util
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]

SERIAL = 'ABCD00001111222233334444'           # made up
OTHER = 'FFFF99998888777766665555'            # made up


def host_module():
    spec = importlib.util.spec_from_file_location('usb_host_test', ROOT / 'category/host/api/v1.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WINDOWS = '\r\n'.join([
    'USB\\VID_0483&PID_374B&MI_01\\6&1A2B3C4D&0&0001|USB Mass Storage Device',
    f'USB\\VID_0483&PID_374B\\{SERIAL}|USB Composite Device',
    'USB\\VID_0483&PID_374B&MI_02\\6&1A2B3C4D&0&0002|Example Virtual COM Port (COM7)',
    'USB\\VID_1234&PID_ABCD\\5&2A3B4C&0&3|Example Keyboard',
    f'USB\\VID_C0DE&PID_0001\\{OTHER.lower()}|',
    'USB\\ROOT_HUB30\\4&11111111&0&0|USB Root Hub (USB 3.0)',
    '',
])

LINUX = '\n'.join([
    '/sys/bus/usb/devices/usb1/idVendor:1d6b',
    '/sys/bus/usb/devices/1-2/idVendor:0483',
    '/sys/bus/usb/devices/1-3/idVendor:1234',
    '/sys/bus/usb/devices/usb1/idProduct:0002',
    '/sys/bus/usb/devices/1-2/idProduct:374b',
    '/sys/bus/usb/devices/1-3/idProduct:abcd',
    '/sys/bus/usb/devices/usb1/serial:0000:00:14.0',
    f'/sys/bus/usb/devices/1-2/serial:{SERIAL}',
    '/sys/bus/usb/devices/usb1/product:xHCI Host Controller',
    '/sys/bus/usb/devices/1-2/product:Example Link',
    '/sys/bus/usb/devices/1-3/product:Example Keyboard',
])

MACOS = '''+-o Root  <class IORegistryEntry, id 0x100000100, retain 30>
  +-o AppleUSBXHCI@01000000  <class AppleUSBXHCI, id 0x100000200, registered, matched, active, busy 0 (1 ms), retain 50>
  | {
  |   "locationID" = 16777216
  | }
  |
  +-o Example Link@01100000  <class IOUSBHostDevice, id 0x100000300, registered, matched, active, busy 0 (2 ms), retain 22>
  | {
  |   "idProduct" = 14155
  |   "USB Product Name" = "Example Link"
  |   "idVendor" = 1155
  |   "USB Serial Number" = "%s"
  |   "kUSBProductString" = "Example Link (string)"
  | }
  |
  +-o Gadget@01200000  <class IOUSBHostDevice, id 0x100000400, registered, matched, active, busy 0 (1 ms), retain 12>
    {
      "idProduct" = 1
      "idVendor" = 49374
      "kUSBSerialNumberString" = "%s"
    }
''' % (SERIAL, OTHER)


def test_usb_is_a_type_with_a_listing_per_system():
    m = host_module()
    assert 'usb' in m.TYPES
    assert set(m.USB_LIST) == {'windows', 'linux', 'darwin'}
    assert 'Get-PnpDevice -PresentOnly' in m.USB_LIST['windows']
    assert '/sys/bus/usb/devices/' in m.USB_LIST['linux']
    assert m.USB_LIST['darwin'].startswith('ioreg -p IOUSB')


def test_the_windows_listing():
    m = host_module()
    assert m.usb_devices_of('windows', WINDOWS) == [
        {'vendor': '0483', 'product': '374b', 'serial': SERIAL, 'name': 'USB Composite Device'},
        {'vendor': '1234', 'product': 'abcd', 'serial': '', 'name': 'Example Keyboard'},     # an id Windows made up
        {'vendor': 'c0de', 'product': '0001', 'serial': OTHER.lower(), 'name': ''},
    ]


def test_the_linux_listing():
    m = host_module()
    assert m.usb_devices_of('linux', LINUX) == [
        {'vendor': '1d6b', 'product': '0002', 'serial': '0000:00:14.0', 'name': 'xHCI Host Controller'},
        {'vendor': '0483', 'product': '374b', 'serial': SERIAL, 'name': 'Example Link'},
        {'vendor': '1234', 'product': 'abcd', 'serial': '', 'name': 'Example Keyboard'},
    ]


def test_the_macos_listing():
    m = host_module()
    assert m.usb_devices_of('darwin', MACOS) == [
        {'vendor': '0483', 'product': '374b', 'serial': SERIAL, 'name': 'Example Link'},
        {'vendor': 'c0de', 'product': '0001', 'serial': OTHER, 'name': 'Gadget'},
    ]


def test_nothing_listed_is_no_device():
    m = host_module()
    for system in ('windows', 'linux', 'darwin', 'plan9'):
        assert m.usb_devices_of(system, '') == []
    assert m.usb_devices_of('plan9', WINDOWS) == []


@pytest.mark.parametrize('usb, expected', [
    ({'vendor': '0483', 'serial': SERIAL}, {'vendor': '0483', 'product': '', 'serial': SERIAL}),
    ({'vendor': '0x483', 'product': '374B', 'serial': ' ' + SERIAL + ' '}, {'vendor': '0483', 'product': '374b', 'serial': SERIAL}),
    ({'vendor': 'C0DE'}, {'vendor': 'c0de', 'product': '', 'serial': ''}),
])
def test_the_declared_identity(usb, expected):
    m = host_module()
    assert m.usb_access_of({'access': {'usb': usb}}) == (expected, None)


@pytest.mark.parametrize('desc, words', [
    ({}, 'no access: usb'),
    ({'access': {'usb': 'x'}}, 'no access: usb'),
    ({'access': {'usb': {'serial': SERIAL}}}, 'no USB vendor id'),
    ({'access': {'usb': {'vendor': 1155, 'serial': SERIAL}}}, 'must be written quoted'),        # YAML read 0x0483 as a number
    ({'access': {'usb': {'vendor': 'zz12'}}}, 'is not a USB id'),
    ({'access': {'usb': {'vendor': '04831'}}}, 'is not a USB id'),
    ({'access': {'usb': {'vendor': '0483', 'serial': 123456}}}, 'must be written quoted'),
])
def test_an_identity_that_cannot_be_read_as_meant_is_refused(desc, words):
    m = host_module()
    usb, why = m.usb_access_of(desc)
    assert usb is None and words in why


def test_matching_ignores_case_and_takes_the_product_when_declared():
    m = host_module()
    devices = m.usb_devices_of('windows', WINDOWS)
    assert [d['serial'] for d in m.usb_matches(devices, '0483', SERIAL.lower())] == [SERIAL]
    assert [d['serial'] for d in m.usb_matches(devices, 'c0de', OTHER)] == [OTHER.lower()]
    assert m.usb_matches(devices, '0483', SERIAL, product='ffff') == []
    assert m.usb_matches(devices, '0484', SERIAL) == []
    assert len(m.usb_matches(devices, '0483')) == 1                  # no serial: every device of the vendor
    assert m.usb_text(devices[0]) == f'0483:374b {SERIAL}' and m.usb_text(devices[1]) == '1234:abcd (no serial)'


# ---- the host category with made-up hosts: nothing leaves this process

def category_of(m, listings, parents=None, here=None, calls=None):
    """A host category whose parents answer from `listings` ({parent alias or None: devices or (None, reason)})."""
    c = m.Category.__new__(m.Category)
    c.cm = SimpleNamespace(error=lambda message: {'return': 1, 'error': message},
                           catch_error=lambda r, **kw: r.get('return', 0) != 0)
    c._adb_lock = threading.Lock()
    c._adb_locks = {}
    c._adb_batch = None
    c._usb_batch = None
    c._jump_memo = None
    parents = parents or {}
    c._get_host = lambda ctx, alias: ({'return': 0, 'host': parents[alias]} if alias in parents
                                      else {'return': 1, 'error': f'no host {alias}'})
    c._here = lambda h: h['alias'] == here
    real_status = m.Category._status
    c._status = lambda ctx, h, *a, **k: (h['status_of_parent'] if 'status_of_parent' in h
                                         else real_status(c, ctx, h, *a, **k))

    def now(ctx, parent, timeout=None):
        key = parent['alias'] if parent is not None else None
        if calls is not None:
            calls.append(key)
        found = listings.get(key)
        if isinstance(found, tuple):
            return found
        return (found or [], 'ok')
    c._usb_devices_now = now
    c._update_state = lambda h, updates: h.setdefault('state', {}).update(updates)
    return c


def board(serial=SERIAL, via=None, product=None):
    usb = {'vendor': '0483', 'serial': serial}
    if product:
        usb['product'] = product
    via_list = via if isinstance(via, list) else ([via] if via else [])
    return {'alias': 'lab-board-1-mcu', 'uid': '0123456789abcdef', 'type': 'usb', 'machine': 'lab-board-1',
            'desc': {'type': 'usb', 'os': 'none', 'access': {'usb': usb}, 'via': via},
            'state': {}, 'via': via_list[0] if via_list else None, 'via_list': via_list,
            'via_resolved': len(via_list) <= 1, 'via_seen': None, 'path': '/nowhere'}


def parent(alias, status='up', shell=None, kernel=None, os=None):
    p = {'alias': alias, 'type': 'ssh', 'status_of_parent': status, 'desc': {'access': {}}, 'state': {}}
    if shell: p['desc']['access']['shell'] = shell
    if kernel: p['state']['kernel'] = kernel
    if os: p['desc']['os'] = os
    return p


def test_status_of_a_board_on_this_machine():
    m = host_module()
    devices = m.usb_devices_of('linux', LINUX)
    c = category_of(m, {None: devices})
    assert c._status({}, board()) == 'up'
    assert c._status({}, board(serial=OTHER)) == 'down'
    assert c._status({}, board(product='ffff')) == 'down'
    assert c._status({}, board(serial='')) == f'no serial declared (connected: 0483:374b {SERIAL})'
    assert category_of(m, {None: []})._status({}, board(serial='')) == 'down'
    assert category_of(m, {None: (None, 'USB listing failed')})._status({}, board()) == 'error: USB listing failed'
    assert category_of(m, {None: (None, 'timeout: no answer in 20s')})._status({}, board()) == 'timeout: no answer in 20s'
    h = board()
    h['desc']['access']['usb']['vendor'] = 1155
    assert c._status({}, h).startswith('error: access: usb: vendor')


def test_status_through_one_parent():
    m = host_module()
    devices = m.usb_devices_of('windows', WINDOWS)
    c = category_of(m, {'lab-pc-ubuntu': devices}, parents={'lab-pc-ubuntu': parent('lab-pc-ubuntu')})
    h = board(via='lab-pc-ubuntu')
    assert c._status({}, h) == 'up'
    assert c._address_text(h) == f'usb 0483:{SERIAL} via lab-pc-ubuntu'
    c = category_of(m, {}, parents={'lab-pc-ubuntu': parent('lab-pc-ubuntu', status='down')})
    assert c._status({}, board(via='lab-pc-ubuntu')) == 'via lab-pc-ubuntu down'


def test_a_board_that_moves_is_found_on_the_parent_that_lists_it():
    m = host_module()
    parents = {'lab-laptop-win': parent('lab-laptop-win'), 'lab-pc-ubuntu': parent('lab-pc-ubuntu'),
               'lab-mac-macos': parent('lab-mac-macos', status='down')}
    listings = {None: m.usb_devices_of('windows', WINDOWS.replace(SERIAL, OTHER)),          # another board here
                'lab-pc-ubuntu': m.usb_devices_of('linux', LINUX)}
    c = category_of(m, listings, parents=parents, here='lab-laptop-win')
    h = board(via=['lab-laptop-win', 'lab-pc-ubuntu', 'lab-mac-macos'])
    assert c._status({}, h) == 'up'
    assert h['via'] == 'lab-pc-ubuntu' and h['via_seen'] is True
    assert h['state']['via_now'] == 'lab-pc-ubuntu' and h['state']['via_seen_at']
    assert [p.split(' (')[0] for p in h['parents']] == ['lab-laptop-win: not connected', 'lab-pc-ubuntu: connected',
                                                       'lab-mac-macos down']
    assert c._address_text(h) == f'usb 0483:{SERIAL} via lab-pc-ubuntu (moves)'
    assert c._row(h, True)['machine'] == 'lab-board-1 @ lab-pc-ubuntu'


def test_a_board_that_moves_and_is_nowhere_is_down():
    m = host_module()
    parents = {'lab-laptop-win': parent('lab-laptop-win'), 'lab-pc-ubuntu': parent('lab-pc-ubuntu')}
    c = category_of(m, {None: [], 'lab-pc-ubuntu': (None, 'USB listing failed on lab-pc-ubuntu')},
                    parents=parents, here='lab-laptop-win')
    h = board(via=['lab-laptop-win', 'lab-pc-ubuntu'])
    assert c._status({}, h) == 'down'
    assert h['via_seen'] is False and 'via_now' not in h['state']
    assert c._address_text(h) == f'usb 0483:{SERIAL} (moves: lab-laptop-win, lab-pc-ubuntu)'
    assert any('USB listing failed' in p for p in h['parents'])


def test_a_parent_is_listed_once_for_the_boards_plugged_into_it():
    m = host_module()
    calls = []
    devices = m.usb_devices_of('linux', LINUX)
    c = category_of(m, {'lab-pc-ubuntu': devices}, parents={'lab-pc-ubuntu': parent('lab-pc-ubuntu')}, calls=calls)
    one, two, three = board(via='lab-pc-ubuntu'), board(serial='', via='lab-pc-ubuntu'), board(serial=OTHER, via='lab-pc-ubuntu')
    for i, h in enumerate((one, two, three)):
        h['alias'] = f'lab-board-{i}-mcu'
    c._status_all({}, [one, two, three])
    assert [one['status'], three['status']] == ['up', 'down'] and two['status'].startswith('no serial declared')
    assert calls == ['lab-pc-ubuntu']
    assert c._usb_batch is None                     # the batch lives only while the status runs


def test_the_listing_follows_the_system_of_the_parent():
    m = host_module()
    c = m.Category.__new__(m.Category)
    c.cm = SimpleNamespace(error=lambda message: {'return': 1, 'error': message})
    sent = []
    c._cmd_run = lambda ctx, h, cmd: sent.append((h['alias'], cmd)) or {'return': 0, 'cmd': 'ssh ' + h['alias']}
    outputs = {'ssh lab-win': WINDOWS, 'ssh lab-pc': LINUX, 'ssh lab-mac': MACOS}
    c._run_quick = lambda cmd, timeout: {'returncode': 0, 'stdout': outputs.get(cmd, ''), 'stderr': '', 'timeout': False}

    win = parent('lab-win', shell='powershell')
    pc = parent('lab-pc', kernel='Linux 6.8.0-90-generic')
    mac = parent('lab-mac', os='macos')
    for p, system in ((win, 'windows'), (pc, 'linux'), (mac, 'darwin')):
        devices, reason = c._usb_devices_now({}, p, 20)
        assert reason == 'ok' and sent[-1] == (p['alias'], m.USB_LIST[system])
        assert m.usb_matches(devices, '0483', SERIAL)

    unknown = parent('lab-box')                     # never probed, no os declared: nothing is listed on a guess
    devices, reason = c._usb_devices_now({}, unknown, 20)
    assert devices is None and 'not known' in reason and sent[-1][0] != 'lab-box'

    cmdhost = parent('lab-old-win', shell='cmd')    # a cmd shell gets PowerShell's own line
    c._usb_devices_now({}, cmdhost, 20)
    assert sent[-1][0] == 'lab-old-win' and '-EncodedCommand' in sent[-1][1]


def test_this_windows_machine_lists_through_an_encoded_powershell_line():
    m = host_module()
    c = m.Category.__new__(m.Category)
    c._usb_system = lambda p: 'windows'
    ran = []
    c._run_quick = lambda cmd, timeout: ran.append(cmd) or {'returncode': 0, 'stdout': WINDOWS, 'stderr': '', 'timeout': False}
    devices, reason = c._usb_devices_now({}, None, 20)
    assert reason == 'ok' and len(devices) == 3
    line = ran[0]
    assert line.startswith('powershell ') and '-EncodedCommand' in line
    code = base64.b64decode(line.split()[-1]).decode('utf-16-le')
    assert m.USB_LIST['windows'] in code


def test_a_failed_or_slow_listing_says_why():
    m = host_module()
    c = m.Category.__new__(m.Category)
    c._usb_system = lambda p: 'linux'
    c._run_quick = lambda cmd, timeout: {'returncode': 0, 'stdout': '', 'stderr': '', 'timeout': True}
    assert c._usb_devices_now({}, None, 7) == (None, 'timeout: no answer in 7s')
    c._run_quick = lambda cmd, timeout: {'returncode': 127, 'stdout': '', 'stderr': 'grep: not found\n', 'timeout': False}
    assert c._usb_devices_now({}, None, 7) == (None, 'USB listing failed: grep: not found')


def test_a_usb_device_runs_no_command_and_its_parents_are_not_asked():
    m = host_module()
    c = category_of(m, {})
    c._resolve_via = lambda *a, **k: pytest.fail('a refusal must not ask the parents')
    h = board(via=['lab-laptop-win', 'lab-pc-ubuntu'])
    for cmd in ('echo x', None):
        r = c._cmd_run({}, h, cmd)
        assert r['return'] == 1 and 'is a USB device: it runs no command' in r['error']
        assert '--use.target--<target>.device=lab-board-1' in r['error']


def test_a_usb_device_has_no_restart_of_its_own():
    m = host_module()
    c = category_of(m, {})
    h = board()
    c._get_host = lambda ctx, alias: {'return': 0, 'host': h}
    c._status = lambda ctx, host, *a, **k: 'up'
    r = c.restart_({'control': {}}, 'lab-board-1-mcu')
    assert r['return'] == 1 and 'is a USB device' in r['error']


def test_the_probe_records_what_the_parent_lists(tmp_path):
    m = host_module()
    written = {}
    c = category_of(m, {'lab-pc-ubuntu': m.usb_devices_of('linux', LINUX)}, parents={'lab-pc-ubuntu': parent('lab-pc-ubuntu')})
    c.cm.utils = SimpleNamespace(files=SimpleNamespace(
        safe_write_file=lambda path, data, **kw: written.update({path: data}) or {'return': 0}))
    c.logger = None
    h = board(via='lab-pc-ubuntu')
    h['path'] = str(tmp_path)
    r = c._probe_one({}, h, 30, False)
    assert r['return'] == 0
    st = r['state']
    assert st['usb'] == {'vendor': '0483', 'product': '374b', 'serial': SERIAL, 'name': 'Example Link'}
    assert st['probed_via'] == 'lab-pc-ubuntu' and st['repos'] == {}
    assert list(written.values()) == [st]

    r = c._probe_one({}, board(serial=OTHER, via='lab-pc-ubuntu'), 30, False)
    assert r['return'] == 1 and 'not connected to lab-pc-ubuntu' in r['error']
    r = c._probe_one({}, board(serial='', via='lab-pc-ubuntu'), 30, False)
    assert r['return'] == 1 and 'no serial declared' in r['error']


def test_other_types_keep_their_address():
    m = host_module()
    c = m.Category.__new__(m.Category)
    adb = {'alias': 'lab-phone', 'type': 'adb', 'via': 'lab-pc', 'via_list': ['lab-pc', 'lab-mac'], 'via_seen': True,
           'desc': {'access': {'serial': 'PHONE0001'}}}
    assert c._address_text(adb) == 'adb PHONE0001 via lab-pc (moves)'
    adb['via_seen'] = False
    assert c._address_text(adb) == 'adb PHONE0001 (moves: lab-pc, lab-mac)'


# ---- a device without a serial number (serial: none) that shows other ids before its firmware is loaded (also:)

STICK = {'vendor': 'aa01', 'product': '0002', 'serial': 'none',                  # made-up ids
         'also': [{'vendor': 'bb03', 'product': '0004', 'state': 'firmware not loaded'}]}

STICK_RUNNING = [
    'USB\\VID_AA01&PID_0002\\5&3C4D5E&0&7|Example Accelerator',
    'USB\\VID_AA01&PID_0099\\EXAMPLE0001|Example Phone',                       # the same vendor, another product
]
STICK_BOOTING = ['USB\\VID_BB03&PID_0004\\5&3C4D5E&0&7|Example Accelerator (DFU)']


def stick(via=None, usb=None):
    h = board(via=via)
    h['alias'] = 'lab-stick-1-tpu'
    h['desc']['access']['usb'] = dict(usb or STICK)
    return h


def test_a_device_without_a_serial_number_is_declared_by_its_ids():
    m = host_module()
    usb, why = m.usb_access_of({'access': {'usb': STICK}})
    assert why is None
    assert usb == {'vendor': 'aa01', 'product': '0002', 'serial': '', 'no_serial': True,
                   'also': [{'vendor': 'bb03', 'product': '0004', 'state': 'firmware not loaded'}]}
    assert m.usb_declared_text(usb) == 'aa01:0002 (no serial)'
    assert m.usb_declared_text({'vendor': '0483', 'product': '', 'serial': SERIAL}) == f'0483:{SERIAL}'
    assert m.usb_declared_text({'vendor': '0483', 'product': '', 'serial': ''}) == '0483:?'


@pytest.mark.parametrize('usb, words', [
    ({'vendor': 'aa01', 'serial': 'none'}, 'needs the product id too'),
    ({'vendor': 'aa01', 'product': '0002', 'serial': 'none', 'also': 'bb03:0004'}, 'must be a list'),
    ({'vendor': 'aa01', 'product': '0002', 'serial': 'none', 'also': ['bb03:0004']}, 'entry 1 must be'),
    ({'vendor': 'aa01', 'product': '0002', 'serial': 'none', 'also': [{'vendor': 'bb03'}]}, 'entry 1: product: missing'),
    ({'vendor': 'aa01', 'product': '0002', 'serial': 'none', 'also': [{'vendor': 47875, 'product': '0004'}]},
     'must be written quoted'),
    ({'vendor': 'aa01', 'product': '0002', 'serial': 'none', 'also': [{'vendor': 'bb03', 'product': 'xyz9'}]},
     'is not a USB id'),
])
def test_a_declaration_without_a_serial_that_cannot_be_read_is_refused(usb, words):
    m = host_module()
    found, why = m.usb_access_of({'access': {'usb': usb}})
    assert found is None and words in why


def test_a_device_without_a_serial_number_is_up_by_its_ids_in_either_state():
    m = host_module()
    running = m.usb_devices_of('windows', '\r\n'.join(STICK_RUNNING))
    booting = m.usb_devices_of('windows', '\r\n'.join(STICK_BOOTING))
    assert category_of(m, {None: running})._status({}, stick()) == 'up'
    assert category_of(m, {None: booting})._status({}, stick()) == 'up'
    assert category_of(m, {None: []})._status({}, stick()) == 'down'
    assert category_of(m, {None: m.usb_devices_of('windows', STICK_RUNNING[1])})._status({}, stick()) == 'down'

    # two of them cannot be told apart: neither is up
    status = category_of(m, {None: running + booting})._status({}, stick())
    assert status.startswith('several connected, no serial tells them apart (aa01:0002 (no serial), bb03:0004')

    # which ids found it
    usb, _ = m.usb_access_of({'access': {'usb': STICK}})
    assert [d['state'] for d in m.usb_found(running + booting, usb)] == ['', 'firmware not loaded']
    plain = dict(STICK, also=[{'vendor': 'bb03', 'product': '0004'}])
    usb, _ = m.usb_access_of({'access': {'usb': plain}})
    assert [d['state'] for d in m.usb_found(booting, usb)] == ['bb03:0004']


def test_a_device_without_a_serial_number_moves_and_is_probed(tmp_path):
    m = host_module()
    parents = {'lab-laptop-win': parent('lab-laptop-win'), 'lab-pc-ubuntu': parent('lab-pc-ubuntu')}
    linux = '\n'.join(['/sys/bus/usb/devices/1-4/idVendor:bb03', '/sys/bus/usb/devices/1-4/idProduct:0004',
                       '/sys/bus/usb/devices/1-4/product:Example Accelerator'])
    listings = {'lab-laptop-win': [], 'lab-pc-ubuntu': m.usb_devices_of('linux', linux)}
    c = category_of(m, listings, parents=parents)
    h = stick(via=['lab-laptop-win', 'lab-pc-ubuntu'])
    assert c._status({}, h) == 'up'
    assert c._address_text(h) == 'usb aa01:0002 (no serial) via lab-pc-ubuntu (moves)'

    written = {}
    c.cm.utils = SimpleNamespace(files=SimpleNamespace(
        safe_write_file=lambda path, data, **kw: written.update({path: data}) or {'return': 0}))
    c.logger = None
    h = stick(via=['lab-laptop-win', 'lab-pc-ubuntu'])
    h['path'] = str(tmp_path)
    r = c._probe_one({}, h, 30, False)
    assert r['return'] == 0
    assert r['state']['usb'] == {'vendor': 'bb03', 'product': '0004', 'serial': '', 'name': 'Example Accelerator',
                                 'state': 'firmware not loaded'}

    c = category_of(m, {'lab-pc-ubuntu': []}, parents=parents)
    r = c._probe_one({}, stick(via='lab-pc-ubuntu'), 30, False)
    assert r['return'] == 1 and 'USB device aa01:0002 (no serial) is not connected to lab-pc-ubuntu' in r['error']

    two = m.usb_devices_of('windows', '\r\n'.join(STICK_RUNNING + STICK_BOOTING))
    c = category_of(m, {'lab-pc-ubuntu': two}, parents=parents)
    r = c._probe_one({}, stick(via='lab-pc-ubuntu'), 30, False)
    assert r['return'] == 1 and 'cannot tell which one' in r['error']
