"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

No record of this repository begins with a byte-order mark (2026-12-16): a `_cmeta.*` or `_desc*.*` file (YAML or
JSON) is UTF-8 without one. An editor on Windows adds one when it saves a file as "UTF-8 with BOM"; a tool that reads
the record as plain UTF-8 then sees U+FEFF before the first key (json.loads refuses such a text, a reader of lines
misses the first key). Offline: the files of the tree, the first three bytes of each record.
"""

import os
import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

SKIP_FOLDERS = {'.git', '__pycache__', 'node_modules', '.pytest_cache'}

BOM = b'\xef\xbb\xbf'


def records():
    """The records of the tree: _cmeta.yaml / _cmeta.json, _desc.yaml and the _desc-<name>.yaml of a model's files."""
    for folder, names, files in os.walk(REPO_ROOT):
        names[:] = [n for n in names if n not in SKIP_FOLDERS]
        for name in files:
            if name.startswith(('_cmeta.', '_desc')) and name.endswith(('.yaml', '.yml', '.json')):
                yield pathlib.Path(folder) / name


def test_the_tree_has_records():
    found = list(records())
    assert len(found) > 100
    assert any(p.name.startswith('_desc-') for p in found)       # a model's record of one file is a record too


def test_no_record_begins_with_a_byte_order_mark():
    marked = []
    for path in records():
        with open(path, 'rb') as f:
            if f.read(3) == BOM:
                marked.append(path.relative_to(REPO_ROOT).as_posix())
    assert marked == [], 'records that begin with a byte-order mark: ' + ', '.join(marked)
