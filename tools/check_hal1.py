"""Compile HAL1 adapter against a locally installed STM32Cube firmware package.

python tools/check_hal1.py COMPILER CUBE_ROOT f7 STM32F767xx bxcan
python tools/check_hal1.py COMPILER CUBE_ROOT g0 STM32G0B1xx fdcan
No vendor files are copied into source control; only an ignored build directory.
"""
import pathlib
import shutil
import subprocess
import sys

compiler, package, family, device, peripheral = sys.argv[1:]
root = pathlib.Path(__file__).resolve().parents[1]
package = pathlib.Path(package)
out = root / ("build-hal1-" + family)
out.mkdir(exist_ok=True)
hal = package / "Drivers" / ("STM32" + family.upper() + "xx_HAL_Driver") / "Inc"
shutil.copyfile(hal / ("stm32" + family + "xx_hal_conf_template.h"),
                out / ("stm32" + family + "xx_hal_conf.h"))
includes = [root/"include", root/"ports/stm32", out, hal,
            package/"Drivers/CMSIS/Include",
            package/"Drivers/CMSIS/Device/ST"/("STM32"+family.upper()+"xx")/"Include"]
args = [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-mthumb",
        "-mcpu=" + ("cortex-m7" if family == "f7" else "cortex-m0plus"),
        "-D"+device, "-DN2K_HAL1_"+peripheral.upper(),
        '-DN2K_HAL_HEADER="stm32'+family+'xx_hal.h"']
args += ["-I"+str(p) for p in includes]
result = subprocess.run(args + ["-c", str(root/"ports/stm32/n2k_stm32_hal1.c"),
                               "-o", str(out/"adapter.o")])
if result.returncode:
    sys.exit(result.returncode)
print("PASS:", device, peripheral, "HAL1 compile")
