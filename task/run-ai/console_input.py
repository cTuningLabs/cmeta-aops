"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

Authors: Grigori Fursin

run-ai --send (2026-12-21): a message typed into the console of a live run of run-ai on this Windows machine, as if
typed there, Enter after it - so that one AI session can hand another a message on the user's word, the other one
named by the cRef of its project ("names change, UIDs stay").

A process of the same user with no console of its own can attach to the console of another process for a moment
(AttachConsole), put key events into its input (WriteConsoleInputW) and leave it (FreeConsole). run-ai starts this
file as such a process (DETACHED_PROCESS): `python console_input.py <pid> 0|1`, the text on its standard input, one line
of JSON on its standard output ({"typed": n} or {"error": "..."}). A program that asked its console for VT input
(Claude Code does: ENABLE_VIRTUAL_TERMINAL_INPUT) gets the characters as they are; one that reads key records gets
each character's key on this keyboard (VkKeyScanW), a control character as its letter with Ctrl. The text goes first,
the Enter alone a moment later: a harness that reads a fast burst of keys as a paste takes the text whole, then the
Enter submits it (a newline inside the text adds a line in Claude Code's prompt).

A harness whose task declares `console_message: paste` (Claude Code, OpenCode) gets the text as a bracketed paste
(ESC[200~ ... ESC[201~), as a terminal pastes, when its console takes VT input (2027-01-02): typed key by key, a "!"
switched OpenCode's prompt to its shell and the message ran as a PowerShell command. Codex shows those marks as text:
key by key for it (it declares nothing).

The same way as the page cserver.ai.sessions types into such a console (its files/console_mirror.py, which also reads
the console); here only what typing needs. Standard library only (ctypes).
"""

import ctypes
import json
import os
import sys
import time

SHIFT, LALT, LCTRL = 0x0010, 0x0002, 0x0008
ENTER_PAUSE = 0.4           # seconds between the text and the Enter
PASTE_START, PASTE_END = '\x1b[200~', '\x1b[201~'


def key_events(text, vt, vk_of=None):
    """The text -> [(down, virtual key, character, control state)], each key down then up, as a keyboard gives them:
    Enter, Tab, Esc and Backspace as their keys, a printable character with its key and shift state on this keyboard
    (vk_of(ch) -> (vk, state); (0, 0) when it has none: the character alone). A control character: as it is for a
    program that asked its console for VT input (vt), else its letter with Ctrl (Ctrl-J for a newline). A key code of
    0 for a printable character is not enough: conhost then read stray characters before the text (2026-12-21)."""
    vk_of = vk_of or (lambda ch: (0, 0))
    out = []

    def key(vk, ch, state=0):
        for down in (True, False):
            out.append((down, vk, ch, state))

    for ch in str(text):
        if ch in '\r\t\x1b':
            key({'\r': 0x0D, '\t': 0x09, '\x1b': 0x1B}[ch], ch)
        elif ch in '\x7f\b':
            key(0x08, ch if vt else '\b')
        elif ord(ch) > 0xFFFF:
            # beyond the first plane: its two UTF-16 units, as a keyboard's input method sends them
            u = ch.encode('utf-16-le')
            for i in (0, 2):
                key(0, u[i:i + 2].decode('utf-16-le', 'surrogatepass'))
        elif ord(ch) < 32:
            if vt:
                key(0, ch)
            else:
                key(0x40 + ord(ch), ch, LCTRL)
        else:
            vk, state = vk_of(ch)
            key(vk, ch, state)
    return out


if os.name == 'nt':
    from ctypes import wintypes

    _k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _u32 = ctypes.WinDLL('user32', use_last_error=True)
    _H = wintypes.HANDLE

    class _KEY(ctypes.Structure):
        _fields_ = [('bKeyDown', wintypes.BOOL), ('wRepeatCount', wintypes.WORD), ('wVirtualKeyCode', wintypes.WORD),
                    ('wVirtualScanCode', wintypes.WORD), ('uChar', wintypes.WCHAR), ('dwControlKeyState', wintypes.DWORD)]

    class _INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [('KeyEvent', _KEY), ('pad', ctypes.c_byte * 16)]
        _fields_ = [('EventType', wintypes.WORD), ('Event', _U)]

    _k32.AttachConsole.argtypes = [wintypes.DWORD]
    _k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                 wintypes.DWORD, _H]
    _k32.CreateFileW.restype = _H
    _k32.WriteConsoleInputW.argtypes = [_H, ctypes.POINTER(_INPUT), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    _k32.GetConsoleMode.argtypes = [_H, ctypes.POINTER(wintypes.DWORD)]
    _k32.CloseHandle.argtypes = [_H]
    _k32.SetConsoleCtrlHandler.argtypes = [ctypes.c_void_p, wintypes.BOOL]
    _u32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    _u32.VkKeyScanW.argtypes = [wintypes.WCHAR]
    _u32.VkKeyScanW.restype = ctypes.c_short
    _INVALID = _H(-1).value


def _vk_of(ch):
    """A printable character's virtual key and shift state on this keyboard, or (0, 0)."""
    scan = _u32.VkKeyScanW(ch)
    if scan == -1 or (scan & 0xFF) == 0xFF:
        return 0, 0
    shift = (scan >> 8) & 0xFF
    return scan & 0xFF, (SHIFT if shift & 1 else 0) | (LCTRL if shift & 2 else 0) | (LALT if shift & 4 else 0)


def _type(pid, text, paste=False):
    """Attach to the console of pid, type the text (paste: as a bracketed paste when the console takes VT input), leave
    -> how many key events were written."""
    _k32.FreeConsole()
    if not _k32.AttachConsole(int(pid)):
        raise OSError('cannot attach to the console of process %d: %s' % (int(pid), ctypes.WinError(ctypes.get_last_error())))
    inp = None
    try:
        # Ctrl-C typed there while this process is in that console is not for it
        _k32.SetConsoleCtrlHandler(None, True)
        inp = _k32.CreateFileW('CONIN$', 0xC0000000, 3, None, 3, 0, None)
        if not inp or inp == _INVALID:
            raise OSError('cannot open the input of that console: %s' % ctypes.WinError(ctypes.get_last_error()))
        mode = wintypes.DWORD()
        vt = bool(_k32.GetConsoleMode(inp, ctypes.byref(mode)) and mode.value & 0x0200)
        events = key_events(PASTE_START + text + PASTE_END if paste and vt else text, vt, vk_of=_vk_of)
        if not events:
            return 0
        arr = (_INPUT * len(events))()
        for i, (down, vk, ch, state) in enumerate(events):
            r = arr[i]
            r.EventType = 1
            k = r.Event.KeyEvent
            k.bKeyDown, k.wRepeatCount, k.wVirtualKeyCode = down, 1, vk
            k.wVirtualScanCode = _u32.MapVirtualKeyW(vk, 0) if vk else 0
            k.uChar, k.dwControlKeyState = ch, state
        n = wintypes.DWORD()
        if not _k32.WriteConsoleInputW(inp, arr, len(events), ctypes.byref(n)):
            raise OSError('cannot type into that console: %s' % ctypes.WinError(ctypes.get_last_error()))
        return n.value
    finally:
        if inp and inp != _INVALID:
            _k32.CloseHandle(inp)
        _k32.FreeConsole()


def type_into(pid, text, enter=True, pause=ENTER_PAUSE, paste=False):
    """The text typed into the console of pid (paste: as a bracketed paste), then (enter) Enter a moment later -> how
    many key events were written."""
    if os.name != 'nt':
        raise OSError('a console of another process is typed into on Windows only')
    n = _type(pid, text, paste) if text else 0
    if enter:
        time.sleep(pause)
        try:
            n += _type(pid, '\r')
        except OSError as e:
            raise OSError(('the text was typed, the Enter after it not: %s' % e) if n else str(e))
    return n


def main(argv):
    """python console_input.py <pid> 0|1 (Enter after the text) [paste], the text on stdin -> one line of JSON."""
    try:
        text = sys.stdin.buffer.read().decode('utf-8')
        answer = {'typed': type_into(int(argv[1]), text, enter=argv[2] == '1', paste=argv[3:4] == ['paste'])}
    except Exception as e:
        answer = {'error': str(e)}
    sys.stdout.write(json.dumps(answer) + '\n')
    sys.stdout.flush()
    return 1 if 'error' in answer else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
