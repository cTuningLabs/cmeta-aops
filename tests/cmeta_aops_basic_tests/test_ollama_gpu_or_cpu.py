"""
Licensed under the Apache License, Version 2.0.
See the COPYRIGHT and LICENSE files in the project root for details.

test-ollama says why a GPU run ran on the CPU: Ollama's own "dropping ..." lines of its server log (2026-11-29, a
Radeon 860M: Ollama's ROCm has no rocBLAS for gfx1152, and its Vulkan path drops integrated GPUs unless
OLLAMA_IGPU_ENABLE is set - the runs on rocm and vulkan said ok at the CPU's speed). Offline: the helper on a log.
"""

import importlib.util
import os

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                   'program', 'test-ollama', 'src', 'program.py')

LOG = '''time=2026-11-29T19:05:02.584+01:00 level=INFO source=routes.go:2484 msg="server config" env="map[]"
time=2026-11-29T19:05:02.912+01:00 level=WARN source=amd.go:470 msg="dropping ROCm device — no rocblas support for gfx target" device=ROCm0 gfx_target=gfx1152 supported="map[gfx1030:true]"
time=2026-11-29T19:05:03.056+01:00 level=INFO source=runner.go:405 msg="dropping integrated GPU; to enable, set OLLAMA_IGPU_ENABLE=1" id=0 library=Vulkan compute=0.0 name=Vulkan0 description="AMD Radeon 860M Graphics (RADV KRACKAN)"
time=2026-11-29T19:05:03.056+01:00 level=INFO source=types.go:50 msg="inference compute" id=cpu library=cpu
'''


def load():
    spec = importlib.util.spec_from_file_location('test_ollama_program_under_test', SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_reasons_ollama_gives_for_a_dropped_gpu(tmp_path):
    m = load()
    log = tmp_path / 'ollama-serve.log'
    log.write_text(LOG, encoding = 'utf-8')
    found = m.dropped_devices(str(log))
    assert found == ['dropping ROCm device — no rocblas support for gfx target gfx1152',
                     'dropping integrated GPU; to enable, set OLLAMA_IGPU_ENABLE=1 AMD Radeon 860M Graphics (RADV KRACKAN)']
    assert m.dropped_devices(str(tmp_path / 'none.log')) == []
    assert set(m.GPU_TARGETS) >= {'cuda', 'rocm', 'vulkan', 'metal'} and 'cpu' not in m.GPU_TARGETS


def test_the_libraries_ollama_computes_with(tmp_path):
    # the CPU only (the GPU dropped), then the iGPU taken through Vulkan while ROCm stays dropped
    m = load()
    log = tmp_path / 'ollama-serve.log'
    log.write_text(LOG, encoding = 'utf-8')
    assert m.compute_libraries(str(log)) == {'cpu'}
    log.write_text(LOG.replace('id=cpu library=cpu', 'id=0 library=Vulkan compute=0.0 name=Vulkan0'), encoding = 'utf-8')
    assert m.compute_libraries(str(log)) == {'vulkan'}
    assert m.LIBRARY_OF['rocm'] not in m.compute_libraries(str(log))
    # an Ollama that prints no such lines: nothing known, nothing refused
    log.write_text('time=... level=INFO msg="server config"\n', encoding = 'utf-8')
    assert m.compute_libraries(str(log)) == set()
