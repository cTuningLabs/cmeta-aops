"""
Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs.

Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

"cx tool setup torch-cpp-prebuilt": LibTorch, the PyTorch C++ distribution, from PyTorch's prebuilt
archives (https://download.pytorch.org/libtorch/) instead of a local build. The archive of the
release (--version, default in _desc.yaml) for this system, CPU and build is downloaded into the
cache, checked against its SHA-256 pinned below and unpacked; tool/torch-cpp --with.build=prebuilt
uses it.

The build ("variant") is cpu, a CUDA build (2.16.0: cu132, cu134, cu135; 2.15.0: cu132, cu134; 2.14.1: cu126,
cu130, cu132) or, on Linux, a ROCm build (2.16.0: rocm10.1, rocm10.2; 2.15.0: rocm7.14, rocm10.0). For --with.compute=cuda it is the newest CUDA build that has code for every GPU of this
machine (their compute capability, from tool/cuda) and whose CUDA version the driver supports;
--with.variant=<build> picks one. macOS has one build, for the CPU and for Apple GPUs (MPS).
"""

import os
import stat
import urllib.parse
import zipfile

from tool_c393ba5c6fa14f66.api.ctool import InitCTool
from tool_c393ba5c6fa14f66.api.common_release import _download, _sha256
from tool_c393ba5c6fa14f66.api.common_libtorch import found_paths_with_versions, add_path_features

BASE = 'https://download.pytorch.org/libtorch'

# The archives of each release: (system, CPU, build) -> (file, SHA-256 of the file). The URL is
# <BASE>/<build>/<file> with "+" as %2B. PyTorch publishes no checksums: the digests are those of
# the archives as downloaded. A release added here needs its CUDA_BUILDS below (cuobjdump of each
# CUDA archive) and its default_version in _desc.yaml.
ARCHIVES = {
    # CUDA 13.2, 13.4 and 13.5; ROCm 10.1 and 10.2 on Linux (no rocm7.14 / rocm10.0 any more). The GPU code of
    # the CUDA builds is that of 2.15.0. Pinned 2026-12-24
    '2.16.0': {
        ('linux', 'amd64', 'cpu'): ('libtorch-shared-with-deps-2.16.0+cpu.zip',
                                    '3e8be57d320902cf3d6811df6771c02e16884318933e9e977809e743b0d90c33'),
        ('linux', 'amd64', 'cu132'): ('libtorch-shared-with-deps-2.16.0+cu132.zip',
                                      'dc7e73284f71791fa61eacce779721121f968baa2f65daecf3ef6c90cf207c48'),
        ('linux', 'amd64', 'cu134'): ('libtorch-shared-with-deps-2.16.0+cu134.zip',
                                      '97540a8844c623ce551f1580536daa7b57c8eb686037be665a950ce1c4b90cdb'),
        ('linux', 'amd64', 'cu135'): ('libtorch-shared-with-deps-2.16.0+cu135.zip',
                                      '0ab22513fd4e0007f2ad27d941f2889daabccbec40630ecbb7f7d39b7a19506b'),
        ('linux', 'amd64', 'rocm10.1'): ('libtorch-shared-with-deps-2.16.0+rocm10.1.zip',
                                         '9ae0515dae9eafb2271c91fa1771c34682de020681b4a1a141ca7d25191d369a'),
        ('linux', 'amd64', 'rocm10.2'): ('libtorch-shared-with-deps-2.16.0+rocm10.2.zip',
                                         'eab91d8a90a331629b0f12930f9da4721b57c67bdfdd4cd6b409f664b784fd4d'),

        ('windows', 'amd64', 'cpu'): ('libtorch-win-shared-with-deps-2.16.0+cpu.zip',
                                      'f8fd2394a6cbe6696c82232959658278e21f4f46e4f5d6b2c0aad5e1642480f3'),
        ('windows', 'amd64', 'cu132'): ('libtorch-win-shared-with-deps-2.16.0+cu132.zip',
                                        '6dc656894da282011d59640582fa4e820cb3d47fa46c5b36d64fe63090abf0c6'),
        ('windows', 'amd64', 'cu134'): ('libtorch-win-shared-with-deps-2.16.0+cu134.zip',
                                        '851061bfc2314d66e0658736e0ff44e2b00b9c0c1f9140c0e954bb24b0a8263d'),
        ('windows', 'amd64', 'cu135'): ('libtorch-win-shared-with-deps-2.16.0+cu135.zip',
                                        'e20470ac97383308719df02cc08976cf33ca8b05082b791a6fac7d2f1a9a6151'),
        ('windows', 'arm64', 'cpu'): ('libtorch-win-arm64-shared-with-deps-2.16.0+cpu.zip',
                                      '03d3aa521c70d67198f0908196099d4b053d1c2a4c19d817e0476027dbe7f588'),

        ('darwin', 'arm64', 'cpu'): ('libtorch-macos-arm64-2.16.0.zip',
                                     '203c87bcf23a3f3cdb8e74f791986da96aaf8c91f770d879c07a852809292952'),
    },

    # CUDA 13.2 and 13.4 only (no cu126 / cu130 any more: a Maxwell, Pascal or Volta GPU has no CUDA build of 2.15);
    # ROCm 7.14 and 10.0 on Linux. Pinned 2026-11-26
    '2.15.0': {
        ('linux', 'amd64', 'cpu'): ('libtorch-shared-with-deps-2.15.0+cpu.zip',
                                    'f26d7550019005bac238fec4ae316b220b006cfcca29b40d7313c50f26875f60'),
        ('linux', 'amd64', 'cu132'): ('libtorch-shared-with-deps-2.15.0+cu132.zip',
                                      '37935f5f267e4dcc8ea388a5cb13d63e3fb8365357e5d8bf22a68d747e0ee50d'),
        ('linux', 'amd64', 'cu134'): ('libtorch-shared-with-deps-2.15.0+cu134.zip',
                                      '786f18f4af224e1caa2f649c8c0db6c3cc3dda98f47e6d8cd863a3c3b86859f5'),
        ('linux', 'amd64', 'rocm7.14'): ('libtorch-shared-with-deps-2.15.0+rocm7.14.zip',
                                         'ae4d94d550cead69d704b20fc01c4f73601448b84eee8ed748ccbe4d8a016106'),
        ('linux', 'amd64', 'rocm10.0'): ('libtorch-shared-with-deps-2.15.0+rocm10.0.zip',
                                         '3bcb8a806faaa9616d26006504871207b81331212ad936d0c8fee87cb447e36b'),

        ('windows', 'amd64', 'cpu'): ('libtorch-win-shared-with-deps-2.15.0+cpu.zip',
                                      '390bdedd984c71c6b8120a99f7179269f8c17c4d53a3b00c76c73915eba5412f'),
        ('windows', 'amd64', 'cu132'): ('libtorch-win-shared-with-deps-2.15.0+cu132.zip',
                                        '06c8bd772e381aefeceee173dcf28033aae21848aa40993842505645f6c06820'),
        ('windows', 'amd64', 'cu134'): ('libtorch-win-shared-with-deps-2.15.0+cu134.zip',
                                        '41c6725bdedd9a1489427dbefa20cee9c1aad556885f728d8f23b736df33a4dc'),
        ('windows', 'arm64', 'cpu'): ('libtorch-win-arm64-shared-with-deps-2.15.0+cpu.zip',
                                      'cb4016ce42ccdf18cb830ac4a33362d17672c81cda7b704b06a8af4706f3d716'),

        ('darwin', 'arm64', 'cpu'): ('libtorch-macos-arm64-2.15.0.zip',
                                     '9fb883c4defb251733a068c6776bc9937e5a20543ed9d5d9c88a395c287a6b70'),
    },

    # The Linux archives have the C++11 ABI only since 2.8: their names lost "cxx11-abi". No CUDA 11.8 or
    # 12.8 build any more; the ROCm line is 7.2 (6.1 GB). Pinned 2026-10-17
    '2.14.1': {
        ('linux', 'amd64', 'cpu'): ('libtorch-shared-with-deps-2.14.1+cpu.zip',
                                    '0f02329a5266153cffa9dc12926ff2221fa626207b894d40bd61905cc2079821'),
        ('linux', 'amd64', 'cu126'): ('libtorch-shared-with-deps-2.14.1+cu126.zip',
                                      '78409e1d17eb439efab01bbdde385ef3531ac3fc651ceda1117317ae9903dc7c'),
        ('linux', 'amd64', 'cu130'): ('libtorch-shared-with-deps-2.14.1+cu130.zip',
                                      'fcd7c4ef28dc9db65ab3e8037c9bbba0bb38f7aa21e56b281e9fc9196ab479fb'),
        ('linux', 'amd64', 'cu132'): ('libtorch-shared-with-deps-2.14.1+cu132.zip',
                                      '3406504c45e2a2d3b74da9cc0579f86d599b8569f991aa76a93fc27945ae3228'),
        ('linux', 'amd64', 'rocm7.2'): ('libtorch-shared-with-deps-2.14.1+rocm7.2.zip',
                                        'cde5cde36fd08548d143096c07385a3a5961de46d795aaeeb9a9d9d56a78a944'),

        ('windows', 'amd64', 'cpu'): ('libtorch-win-shared-with-deps-2.14.1+cpu.zip',
                                      '28ffdde0a7ff3b431139709b4a91b8b6d59fde3be67b76fd88d0c913ef8973f7'),
        ('windows', 'amd64', 'cu126'): ('libtorch-win-shared-with-deps-2.14.1+cu126.zip',
                                        '7e65f208302ebd8501fe6beba69ce2a8b582a3d1caf17b3f00fc0b7ecd20d6e8'),
        ('windows', 'amd64', 'cu130'): ('libtorch-win-shared-with-deps-2.14.1+cu130.zip',
                                        'b86d779a49928a30d24bd13b386b2843ed2fda8e93ea9abb625b2bba1928fd2a'),
        ('windows', 'amd64', 'cu132'): ('libtorch-win-shared-with-deps-2.14.1+cu132.zip',
                                        '396dc4285490df8ab1ee8a8e67bebb42b6766e3b07bd65d227994aa165a02e22'),
        ('windows', 'arm64', 'cpu'): ('libtorch-win-arm64-shared-with-deps-2.14.1+cpu.zip',
                                      '7b068e63e30285c7342ad72bf26b921c04622315c5caf3313afda254b5fd102c'),

        ('darwin', 'arm64', 'cpu'): ('libtorch-macos-arm64-2.14.1.zip',
                                     '6ab4e92bed813981cb26434db0ea12aaae7ce7c548d031a5b25032a286de1b58'),
    },

    '2.7.1': {
        ('linux', 'amd64', 'cpu'): ('libtorch-cxx11-abi-shared-with-deps-2.7.1+cpu.zip',
                                    '63d572598c8d532128a335018913e795c1bbb32602ce378896dc8cfbb5590976'),
        ('linux', 'amd64', 'cu118'): ('libtorch-cxx11-abi-shared-with-deps-2.7.1+cu118.zip',
                                      '65a33ca2751af31c0a6ae8b6e8b727c242ae1c41d294da97471de9c95ecb5406'),
        ('linux', 'amd64', 'cu126'): ('libtorch-cxx11-abi-shared-with-deps-2.7.1+cu126.zip',
                                      '4a7ffb0c0f6c3b02fb14e7790143dfb2fbb2973c41f107357da57bcddd196077'),
        ('linux', 'amd64', 'cu128'): ('libtorch-cxx11-abi-shared-with-deps-2.7.1+cu128.zip',
                                      'ae513b437ae99150744ef1d06b02a4ecbbb9275c9ffe540c88909623e3293041'),

        # The ROCm build (its folder is the ROCm line, rocm6.3): 4.4 GB, the ROCm runtime inside
        ('linux', 'amd64', 'rocm6.3'): ('libtorch-cxx11-abi-shared-with-deps-2.7.1+rocm6.3.zip',
                                        'd89efeff9aa90ab5cf924c51141d6b21556252ea611bb4b6bf4af5029874f963'),
        ('windows', 'amd64', 'cpu'): ('libtorch-win-shared-with-deps-2.7.1+cpu.zip',
                                      'a294845080d67ff579073b7b6e17e7da1cc856dde6e63fca2d71498b482580f8'),
        ('windows', 'amd64', 'cu118'): ('libtorch-win-shared-with-deps-2.7.1+cu118.zip',
                                        '186aa930c1510482153be939e573937fc6682ad527ba86500f50266c8f418428'),
        ('windows', 'amd64', 'cu126'): ('libtorch-win-shared-with-deps-2.7.1+cu126.zip',
                                        '3d63369698dd145ae11c4a0629c51014a05b4bead4a5aac76f784cfaa7543b8b'),
        ('windows', 'amd64', 'cu128'): ('libtorch-win-shared-with-deps-2.7.1+cu128.zip',
                                        'bdbf643d648e2bf9e8603472d6c6ff4bae5f79a49fe4776f215b4c45c90a7f19'),
        ('windows', 'arm64', 'cpu'): ('libtorch-win-arm64-shared-with-deps-2.7.1+cpu.zip',
                                      'f9dd47c792c900601f08265ddc0186036e01503ada7895f0c7c90f8af64fbc4b'),
        ('darwin', 'arm64', 'cpu'): ('libtorch-macos-arm64-2.7.1.zip',
                                     'aa89ac85b91c83d0f976f8d135330d51e38ab777b26ec24f312fd58d079314cb'),
    },
}

# The CUDA builds of each release per system: their CUDA version (x10) and the GPU architectures
# (compute capability x10) their CUDA library has code for (cuobjdump --list-elf of libtorch_cuda.so,
# torch_cuda.dll). Code for X.y also runs on X.z, z >= y.
CUDA_BUILDS = {
    '2.16.0': {
        ('linux', 'cu132'): (132, [75, 80, 86, 89, 90, 100, 103, 120]),
        ('linux', 'cu134'): (134, [75, 80, 86, 89, 90, 100, 103, 120]),
        ('linux', 'cu135'): (135, [75, 80, 86, 89, 90, 100, 103, 120]),
        ('windows', 'cu132'): (132, [75, 80, 86, 89, 90, 100, 103, 120]),
        ('windows', 'cu134'): (134, [75, 80, 86, 89, 90, 100, 103, 120]),
        ('windows', 'cu135'): (135, [75, 80, 86, 89, 90, 100, 103, 120]),
    },

    # sm_121 only as sm_121a (its own architecture, left out) since 2.15
    '2.15.0': {
        ('linux', 'cu132'): (132, [75, 80, 86, 89, 90, 100, 103, 120]),
        ('linux', 'cu134'): (134, [75, 80, 86, 89, 90, 100, 103, 120]),
        ('windows', 'cu132'): (132, [75, 80, 86, 89, 90, 100, 103, 120]),
        ('windows', 'cu134'): (134, [75, 80, 86, 89, 90, 100, 103, 120]),
    },

    # CUDA 13 dropped Maxwell, Pascal and Volta (sm_50-sm_70): those GPUs take cu126
    '2.14.1': {
        ('linux', 'cu126'): (126, [50, 60, 70, 75, 80, 86, 89, 90]),
        ('linux', 'cu130'): (130, [75, 80, 86, 89, 90, 100, 103, 120, 121]),
        ('linux', 'cu132'): (132, [75, 80, 86, 89, 90, 100, 103, 120, 121]),
        ('windows', 'cu126'): (126, [50, 60, 61, 70, 75, 80, 86, 89, 90]),
        ('windows', 'cu130'): (130, [75, 80, 86, 89, 90, 100, 103, 120, 121]),
        ('windows', 'cu132'): (132, [75, 80, 86, 89, 90, 100, 103, 120, 121]),
    },

    '2.7.1': {
        ('linux', 'cu118'): (118, [37, 50, 60, 70, 75, 80, 86]),
        ('linux', 'cu126'): (126, [50, 60, 70, 75, 80, 86, 89, 90]),
        ('linux', 'cu128'): (128, [50, 52, 60, 61, 70, 75, 80, 86, 89, 90, 100, 101, 120]),
        ('windows', 'cu118'): (118, [37, 50, 60, 61, 70, 75, 80, 86, 90]),
        ('windows', 'cu126'): (126, [50, 60, 61, 70, 75, 80, 86, 89, 90]),
        ('windows', 'cu128'): (128, [50, 60, 61, 70, 75, 80, 86, 89, 90, 100, 120]),
    },
}

LIBRARY = {'windows': 'torch.dll', 'darwin': 'libtorch.dylib'}


def compute_list(compute):
    """--with.compute as a list (cpu by default)."""
    if isinstance(compute, str):
        compute = [c.strip() for c in compute.split(',') if c.strip()]
    return list(compute or ['cpu'])


def requested_compute(ctx, _with):
    """--with.compute, else the compute of the program's target, else cpu."""
    return compute_list(_with.get('compute') or ctx['tasks']['global'].get('target', {}).get('compute'))


def runs_on(archs, cc):
    """Whether code for the GPU architectures `archs` (86, 120, ...) runs on compute capability `cc`."""
    return any(a // 10 == cc // 10 and a % 10 <= cc % 10 for a in archs)


def choose_variant(version, system, compute, gpus = None, driver_cuda = None, variant = None):
    """
    The build to download for a release, system (uname, uarch) and compute: (build, None) or
    (None, error). gpus: the compute capabilities (x10) of the GPUs; driver_cuda: the driver's CUDA
    version (x10); variant: the build asked for.
    """
    archives = ARCHIVES.get(version)
    if not archives:
        return None, f'no prebuilt LibTorch {version} is known (known: {", ".join(sorted(ARCHIVES))})'
    builds = sorted(b for (s, a, b) in archives if (s, a) == tuple(system))
    if not builds:
        return None, f'no prebuilt LibTorch {version} for {system[0]} {system[1]}'
    if variant:
        if variant not in builds:
            return None, f'no LibTorch {version} build "{variant}" for {system[0]} {system[1]} (builds: {", ".join(builds)})'
        return variant, None

    # The ROCm builds: the newest ROCm line the release has for this system (the archive carries its
    # own ROCm runtime, so it also runs on a machine with a newer ROCm)
    if 'rocm' in compute:
        rocm_builds = sorted((b for b in builds if b.startswith('rocm')), key = lambda b: [int(x) for x in b[4:].split('.')])
        if not rocm_builds:
            return None, f'no ROCm build of LibTorch {version} for {system[0]} {system[1]}: build it from source (tool/torch-cpp)'
        return rocm_builds[-1], None

    other = [c for c in compute if c not in ('cpu', 'cuda', 'metal')]
    if other:
        return None, f'no prebuilt LibTorch for {", ".join(other)} here: build it from source (tool/torch-cpp)'
    if 'cuda' not in compute:
        return ('cpu', None) if 'cpu' in builds else (None, f'no CPU build of LibTorch {version} for {system[0]} {system[1]}')

    cuda = {b: v for (s, b), v in CUDA_BUILDS.get(version, {}).items() if s == system[0]}
    candidates = [b for b in builds if b in cuda]
    if not candidates:
        return None, f'no CUDA build of LibTorch {version} for {system[0]} {system[1]}'
    if gpus:
        candidates = [b for b in candidates if all(runs_on(cuda[b][1], cc) for cc in gpus)]
        if not candidates:
            ccs = ', '.join(f'{cc // 10}.{cc % 10}' for cc in sorted(set(gpus)))
            return None, (f'no CUDA build of LibTorch {version} has code for the GPUs here (compute capability '
                          f'{ccs}): ' + '; '.join(f'{b}: ' + ' '.join(f'{a // 10}.{a % 10}' for a in cuda[b][1])
                                                  for b in sorted(cuda)))
    if driver_cuda:
        supported = [b for b in candidates if cuda[b][0] <= driver_cuda]

        # CUDA's minor version compatibility: a 12.x runtime also runs with an older 12.x driver
        same_major = [b for b in candidates if cuda[b][0] // 10 == driver_cuda // 10]
        candidates = supported or same_major
        if not candidates:
            return None, f'the NVIDIA driver supports CUDA {driver_cuda // 10}.{driver_cuda % 10}, older than the CUDA builds of LibTorch {version}'
    return max(candidates, key = lambda b: cuda[b][0]), None


def archive(version, system, variant):
    """(url, file, sha256) of a build."""
    name, sha256 = ARCHIVES[version][(system[0], system[1], variant)]
    return f'{BASE}/{variant}/{urllib.parse.quote(name)}', name, sha256


def extract(path, dest):
    """Unpack a zip, keeping the permissions and symbolic links of the files (POSIX)."""
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            mode = (info.external_attr >> 16) & 0xFFFF
            target = os.path.join(dest, info.filename)
            if os.name != 'nt' and stat.S_ISLNK(mode):
                os.makedirs(os.path.dirname(target), exist_ok = True)
                if os.path.lexists(target):
                    os.remove(target)
                os.symlink(z.read(info).decode(), target)
                continue
            z.extract(info, dest)
            if os.name != 'nt' and not info.is_dir() and mode & 0o777:
                os.chmod(target, mode & 0o777)


def cuda_of_variant(variant):
    """The CUDA version of a build's name: cu134 -> 13.4, cu126 -> 12.6, cu92 -> 9.2 ('' for another build)."""
    digits = variant[2:] if variant.startswith('cu') else ''
    return f'{digits[:-1]}.{digits[-1]}' if digits.isdigit() and len(digits) >= 2 else ''


def pe_imports(path):
    """
    The DLL names a Windows DLL or program imports (its import table and its delay-load table), read from the
    file's headers alone: the standard library, no other tool. [] for a file that is no PE file.
    """
    import struct
    names = []
    with open(path, 'rb') as f:
        def read(offset, size):
            f.seek(offset)
            return f.read(size)
        head = read(0, 64)
        if head[:2] != b'MZ':
            return []
        pe = struct.unpack_from('<I', head, 0x3C)[0]
        coff = read(pe, 24)
        if coff[:4] != b'PE\0\0':
            return []
        sections, optional_size = struct.unpack_from('<H', coff, 6)[0], struct.unpack_from('<H', coff, 20)[0]
        optional = read(pe + 24, optional_size)
        magic = struct.unpack_from('<H', optional, 0)[0]
        directories = 112 if magic == 0x20b else 96
        table = read(pe + 24 + optional_size, 40 * sections)
        spans = [struct.unpack_from('<IIII', table, 40 * i + 8) for i in range(sections)]

        def offset_of(rva):
            for vsize, vaddr, rsize, raddr in spans:
                if vaddr <= rva < vaddr + max(vsize, rsize):
                    return raddr + rva - vaddr
            return None

        def text_at(rva):
            o = offset_of(rva)
            if o is None:
                return ''
            raw = read(o, 260)
            return raw.split(b'\0', 1)[0].decode('ascii', 'replace')

        # (index 1: the imports, 20 bytes per entry, its name at 12; index 13: the delay-loaded ones, 32 bytes, name at 4)
        for index, size, at in ((1, 20, 12), (13, 32, 4)):
            rva = struct.unpack_from('<I', optional, directories + 8 * index)[0]
            o = offset_of(rva) if rva else None
            while o is not None:
                entry = read(o, size)
                if len(entry) < size or not any(entry):
                    break
                name = text_at(struct.unpack_from('<I', entry, at)[0])
                if name and name not in names:
                    names.append(name)
                o += size
    return names


class CTool(InitCTool):
    """
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, module_file_path = __file__, **kwargs)

    ############################################################
    def check_params(self,
                     ctx: dict,
                     params: dict = {},
                     cparams: dict = {},
    ):
        _with = params.setdefault('with', {})
        _with['compute'] = requested_compute(ctx, _with)
        variant = str(_with.get('variant') or '').strip().lower()
        if variant:
            _with['variant'] = variant
        else:
            _with.pop('variant', None)
        return {'return': 0}

    ############################################################
    def variant(self, ctx, params):
        """The build of this setup: (version, build, None) or (None, None, error)."""
        _global = ctx['tasks']['global']
        host = _global['host']['os']
        system = (host['uname'], str(host.get('uarch', '')).lower())

        version = params.get('version_simple') or params.get('version') or self.cdesc['default_version']
        if version not in ARCHIVES:
            return None, None, (f'the prebuilt LibTorch needs a known release, such as {self.cdesc["default_version"]} '
                                f'(known: {", ".join(sorted(ARCHIVES))})')

        _with = params.get('with', {})
        features = _global.get('cuda', {}).get('features', {})
        gpus = [int(d['compute_cap_int']) for d in features.get('devices', []) if d.get('compute_cap_int')]
        driver_cuda = features.get('versions', {}).get('cuda_version_int')
        variant = str(_with.get('variant') or '').strip().lower() or None

        build, error = choose_variant(version, system, requested_compute(ctx, _with), gpus = gpus,
                                      driver_cuda = driver_cuda, variant = variant)
        return version, build, error

    ############################################################
    def customize_tool_cache_artifact(self,
                                      ctx: dict,
                                      result: dict,
                                      params: dict,
                                      cache_tags: list,
                                      cache_params: dict,
                                      cache_features: dict,
                                      **misc,
    ):
        """
        The build is part of the cache identity: one entry per build (cpu, cu126, ...).
        """
        version, build, error = self.variant(ctx, params)
        if error:
            return self.cm.error(error)
        cache_params.setdefault('with', {})['variant'] = build
        return {'return': 0}

    ############################################################
    def install(self,
                ctx: dict,
                params: dict,
                cmd: str = None,
                *misc: dict,
    ):
        """
        Download, check and unpack the archive of the build.
        """
        con = params.get('control', {}).get('con', False)
        version, build, error = self.variant(ctx, params)
        if error:
            return self.cm.error(error)

        host = ctx['tasks']['global']['host']['os']
        system = (host['uname'], str(host.get('uarch', '')).lower())
        url, name, sha256 = archive(version, system, build)
        if con:
            print(f'INFO: LibTorch {version} ({build}) from {url}')

        r = _download(self, ctx, params, url, 'download', name)
        if r['return'] > 0:
            return r
        digest = _sha256(r['path'])
        if digest != sha256:
            os.remove(r['path'])
            return self.cm.error(f'SHA-256 mismatch for {name}: expected {sha256}, got {digest}')

        content = os.path.join(os.getcwd(), 'content')
        extract(r['path'], content)
        os.remove(r['path'])

        lib = os.path.join(content, 'libtorch', 'lib', LIBRARY.get(system[0], 'libtorch.so'))
        if not os.path.isfile(lib):
            return self.cm.error(f'no {os.path.basename(lib)} in {name}')
        return {'return': 0, 'install_cmd': None, 'found_path': lib}

    ############################################################
    def detect_versions(self,
                        ctx: dict,
                        paths: list,
                        params: dict = {},
    ):
        found = found_paths_with_versions(paths, params.get('with', {}))
        return {'return': 0, 'found_paths_with_versions': found} if found else {'return': 0}

    ############################################################
    def check_features(self,
                       ctx: dict,
                       paths: list,
                       params: dict = {},
    ):
        """
        home, lib, include of the unpacked LibTorch; its lib folder for the run time library path.
        """
        paths = add_path_features(self, paths)
        version, build, error = self.variant(ctx, params)
        for p in paths:
            features = p.setdefault('features', {})
            features['paths']['found_dynamic_lib_paths'] = [features['paths']['lib']]
            if build:
                features['variant'] = build
        return {'return': 0, 'paths': paths}

    ############################################################
    def finish_dynamic_result(self,
                              ctx: dict,
                              result: dict = {},
                              params: dict = {},
    ):
        """
        A CUDA build whose archive does not carry the CUDA libraries (cuda_libs_apart of _desc.yaml: Windows from
        2.16 on): the libraries of the toolkit (tool lib-cuda) and cuDNN (tool lib-cudnn) are set up, and the folders
        of their DLLs follow LibTorch's lib in the run time library paths. Here, so that a reused result gets them too.
        """
        if result.get('return', 0) > 0 or params.get('version_check', False):
            return {'return': 0}

        features = result.get('features') or {}
        version = str(result.get('version') or params.get('version_simple') or '')
        lib = (features.get('paths') or {}).get('lib') or ''
        r = self.cuda_libs_apart(ctx, version, str(features.get('variant') or ''), lib)
        if r['return'] > 0:
            return r
        if r['folders']:
            dyn = features.setdefault('paths', {}).setdefault('found_dynamic_lib_paths', [])
            dyn.extend(f for f in r['folders'] if f not in dyn)
            features['cuda_libs_apart'] = r['folders']
            # (the task setup keeps a change only when it is handed back as 'result')
            return {'return': 0, 'result': result}
        return {'return': 0}

    ############################################################
    def cuda_libs_apart(self, ctx, version, variant, lib = ''):
        """
        The folders of the CUDA libraries a build needs beside its archive: {'return': 0, 'folders': [...]}, with no
        folder when its archive carries them (another system, an older release, a build for no CUDA).

        The libraries are those of the CUDA version the build was made with (cu134: 13.4): its DLL names carry that
        version (CUPTI's cupti64_2026.3.1.dll belongs to CUDA 13.4 alone). That toolkit is set up by tool nvcc with
        the libraries of cuda_libs_names (from NVIDIA's archives into the cMeta cache when this machine has no such
        toolkit), in a run of its own: tool nvcc keeps one storage key (nvcc) in a run, so asked in this run it would
        give the compiler the program builds with, whatever version is asked; and that compiler stays as it was chosen.
        cuDNN comes from tool lib-cudnn. Then every CUDA DLL that LibTorch's own DLLs import (lib, its lib folder) is
        looked for in those folders, and a missing one is named here rather than at the program's start.
        """
        _global = ctx['tasks']['global']
        uname = _global['host']['os']['uname']
        since = (self.cdesc.get('cuda_libs_apart') or {}).get(uname)
        numbers = lambda v: tuple(int(x) for x in str(v).split('.')[:2] if x.isdigit())
        cuda = cuda_of_variant(variant)
        if not since or not cuda or not version or numbers(version) < numbers(since):
            return {'return': 0, 'folders': []}

        con = ctx['control'].get('con', False)
        quiet = ctx['control'].get('quiet', False)
        verbose = ctx['control'].get('verbose', False)

        if con:
            print(f'cMeta info: PyTorch\'s LibTorch {version} ({variant}) for {uname} carries no CUDA libraries: '
                  f'they come from the CUDA {cuda} toolkit (tool nvcc) and cuDNN (tool lib-cudnn)')

        folders = []
        homes = []

        # The toolkit of the build's CUDA version: a run of its own (no ctx), its result read from the answer
        r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': 'setup,a2f9b61079ce4333',
                            'name': 'nvcc,7f0e9193fef74919', 'version': cuda,
                            'with': {'cuda_libs': list(self.cdesc.get('cuda_libs_names') or [])},
                            'con': con, 'quiet': quiet, 'verbose': verbose})
        if self.cm.catch_error(r, fail16 = True): return r
        toolkit = ((r.get('features') or {}).get('paths') or {}).get('home') or ''
        if not toolkit:
            return self.cm.error(f'tool nvcc {cuda} was set up, but its answer names no folder (features.paths.home)')
        homes.append(toolkit)

        # cuDNN (one for a CUDA major version: cudnn64_9.dll): a run of its own too, so that the program's own run
        # gets no tool it did not ask for (its dynamic libraries would change the run's library path)
        r = self.cm.access({'category': 'task,c36be4b9314a45e0', 'command': 'run', 'arg1': 'setup,a2f9b61079ce4333',
                            'name': 'lib-cudnn,440a30eb25b64853', 'con': con, 'quiet': quiet, 'verbose': verbose})
        if self.cm.catch_error(r, fail16 = True): return r
        paths = (r.get('features') or {}).get('paths') or {}
        if paths.get('home'):
            homes.append(paths['home'])
        for folder in (paths.get('dynamic_libs') or [paths.get('dynamic_lib')]):
            if folder and folder not in folders:
                folders.append(folder)

        # Every CUDA DLL LibTorch imports (names beginning with cu or nv that its own lib folder does not hold): looked
        # for in cuDNN's DLL folder, then anywhere in the toolkit (bin/x64, extras/CUPTI/lib64, ...) - one walk per home
        own = {n.lower() for n in os.listdir(lib)} if lib and os.path.isdir(lib) else set()
        wanted = []
        for dll in sorted(os.listdir(lib)) if own else []:
            if dll.lower().endswith('.dll'):
                for name in pe_imports(os.path.join(lib, dll)):
                    low = name.lower()
                    if low not in own and low.startswith(('cu', 'nv')) and low not in wanted:
                        wanted.append(low)

        left = [n for n in wanted if not any(os.path.isfile(os.path.join(folder, n)) for folder in folders)]
        for home in homes:
            for root, _dirs, files in os.walk(home):
                here = {f.lower() for f in files}
                hits = [n for n in left if n in here]
                if hits:
                    if root not in folders:
                        folders.append(root)
                    left = [n for n in left if n not in hits]
                if not left:
                    break

        if left:
            return self.cm.error(f'LibTorch {version} ({variant}) imports {", ".join(left)}, which the CUDA {cuda} '
                                 f'toolkit and cuDNN set up here do not have (looked in {"; ".join(homes)})')

        return {'return': 0, 'folders': folders}
