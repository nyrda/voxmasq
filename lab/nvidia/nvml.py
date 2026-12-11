"""The card's name, driver, memory and load through NVML, for when nvidia-smi fails.

nvml.py          prints the card once
nvml.py MS       prints `time,memory_used_mib,gpu_percent,power_w` every MS milliseconds
"""

import ctypes
import sys
import time


class Memory(ctypes.Structure):
    _fields_ = [
        ("total", ctypes.c_ulonglong),
        ("free", ctypes.c_ulonglong),
        ("used", ctypes.c_ulonglong),
    ]


class Utilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


nvml = ctypes.CDLL("/run/opengl-driver/lib/libnvidia-ml.so.1")


def check(result):
    if result:
        raise RuntimeError(f"NVML error {result}")


check(nvml.nvmlInit_v2())
device = ctypes.c_void_p()
check(nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(device)))
memory, load, power = Memory(), Utilization(), ctypes.c_uint()

if len(sys.argv) == 1:
    name, driver = ctypes.create_string_buffer(96), ctypes.create_string_buffer(80)
    check(nvml.nvmlDeviceGetName(device, name, 96))
    check(nvml.nvmlSystemGetDriverVersion(driver, 80))
    check(nvml.nvmlDeviceGetMemoryInfo(device, ctypes.byref(memory)))
    print(f"{name.value.decode()}, driver {driver.value.decode()}, {memory.total >> 20} MiB")
    sys.exit()

interval = int(sys.argv[1]) / 1000
while True:
    check(nvml.nvmlDeviceGetMemoryInfo(device, ctypes.byref(memory)))
    check(nvml.nvmlDeviceGetUtilizationRates(device, ctypes.byref(load)))
    watts = (
        power.value / 1000 if nvml.nvmlDeviceGetPowerUsage(device, ctypes.byref(power)) == 0 else -1
    )
    print(f"{time.time():.1f},{memory.used >> 20},{load.gpu},{watts:.1f}", flush=True)
    time.sleep(interval)
