"""Compile library/ports against a real Cube project without editing that project.

Usage: python tools/check_stm32.py path/to/compile_commands.json
Uses the existing project's target flags, installed HAL and FreeRTOS headers.
Produces objects only, not a flashed or linked board image.
"""
import json
import pathlib
import shlex
import subprocess
import sys

root = pathlib.Path(__file__).resolve().parents[1]
database = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
entry = next(e for e in database if pathlib.Path(e["file"]).name == "main.c")
raw = entry.get("arguments") or shlex.split(entry["command"], posix=False)
args = []
skip = False
for arg in raw:
    arg = arg.strip('"')
    if skip:
        skip = False
        continue
    if arg in ("-o", "-c"):
        skip = True
        continue
    if arg.startswith("-std="):
        continue
    args.append(arg)
out = root / "build-stm32"
out.mkdir(exist_ok=True)
args += ["-std=c11", "-Wall", "-Wextra", "-Werror", "-I"+str(root/"include"),
         "-I"+str(root/"ports/stm32"), "-I"+str(root/"ports/freertos")]
sources = list((root/"src").glob("*.c")) + [root/"ports/stm32/n2k_stm32_hal2.c",
                                           root/"ports/freertos/n2k_freertos.c",
                                           root/"examples/stm32c552_freertos.c"]
for source in sources:
    result = subprocess.run(args + ["-c", str(source), "-o", str(out/(source.stem+".o"))],
                            cwd=entry["directory"])
    if result.returncode:
        sys.exit(result.returncode)
    print("Compiled:", source.relative_to(root))
print("PASS: STM32C552 / HAL2 / FreeRTOS compile (not a hardware test)")
