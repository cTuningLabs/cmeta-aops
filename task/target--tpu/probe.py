"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

The probe of the target tpu (detect-targets calls probe(host)): the Google TPU chips on this machine's PCI bus, as JAX
counts them (jax/_src/hardware_utils.py, num_available_tpu_chips_and_device_id) - the PCI functions ending in ".0"
whose vendor is Google's and whose device is one of the TPU ids of tpu_pci in this target's _desc.yaml. Files of /sys
only: no metadata server, no network, nothing installed.
"""

import glob
import os

import yaml


def _table():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '_desc.yaml'), encoding = 'utf-8') as f:
        return (yaml.safe_load(f) or {}).get('tpu_pci') or {}


def _read(path):
    try:
        with open(path, encoding = 'utf-8') as f:
            return f.read().strip().lower()
    except OSError:
        return ''


def count_chips(root = '/sys/bus/pci/devices', table = None):
    """{generation: number of chips} of the TPU chips under a PCI devices folder (a test gives its own root)."""
    table = table or _table()
    vendor = str(table.get('vendor') or '').lower()
    devices = {str(k).lower(): str(v) for k, v in (table.get('devices') or {}).items()}
    found = {}
    for vendor_path in sorted(glob.glob(os.path.join(root, '*', 'vendor'))):
        folder = os.path.dirname(vendor_path)
        if not os.path.basename(folder).endswith('.0') or _read(vendor_path) != vendor:
            continue
        generation = devices.get(_read(os.path.join(folder, 'device')))
        if generation:
            found[generation] = found.get(generation, 0) + 1
    return found


def probe(host):
    """detect-targets' contract: {'present', 'devices', 'versions'}."""
    if os.name == 'nt' or not os.path.isdir('/sys/bus/pci/devices'):
        return {'present': False, 'devices': [], 'versions': {}}
    found = count_chips()
    devices = [f'{n} x TPU {g} chip' + ('s' if n > 1 else '') for g, n in sorted(found.items())]
    versions = {'tpu': ','.join(sorted(found))} if found else {}
    accel = os.environ.get('TPU_ACCELERATOR_TYPE')       # set on some TPU VMs; read, never asked of the metadata server
    if found and accel:
        versions['accelerator_type'] = accel
    return {'present': bool(found), 'devices': devices, 'versions': versions}
