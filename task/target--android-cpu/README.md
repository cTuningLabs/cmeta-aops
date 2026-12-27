# Android CPU target

Existing serial selection remains supported. To select and reconnect an Android
fleet device, pass its host name instead of remembering a changing Wi-Fi serial:

```bat
cx task run target--android-cpu --device_host=my-watch -q
cx program run test-nmm-c-cpu android-cpu --use.target--android-cpu.device_host=my-watch -q
```

The optional device_host setting calls cx host connect before enumerating ADB
transports, then selects the returned serial. This also feeds the Android GPU
and NPU targets that depend on the selected Android CPU target. Without
--device_host the existing selection behavior is unchanged.

## Core clusters

A phone or a headset mixes big, middle and little cores. The target reads each core's capacity
(`/sys/devices/system/cpu/cpu<N>/cpu_capacity`, the scheduler's measure: 1024 for the most capable)
and frequency range (`cpufreq/cpuinfo_max_freq`, `cpuinfo_min_freq`), and the CPU part of each core
(`/proc/cpuinfo`). Cores with the same capacity and frequencies are one cluster. The clusters are the
features `nperflevels`, `performance_levels` and `core_classes` (kind `perflevel`), the most capable
first (`perflevel0`, as macOS numbers its levels). Each level gives `cpus`, `logicalcpu`, `capacity`,
`max_freq_khz`, `min_freq_khz` and `cpu_parts` (`<implementer>:<part>`). A device that tells nothing of
its cores keeps one level with every core, as before. An entry made before keeps its single level
until it is made again (`--use.target--android-cpu.update`).

Pairing/keep-alive and wireless fleet declaration are documented in
[keep-adb-connection-alive](../keep-adb-connection-alive/README.md).
