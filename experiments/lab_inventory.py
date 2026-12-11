#!/usr/bin/env python3
"""Read-only machine inventory for research. Prints a report, then METRICS_JSON {...}."""
import glob, json, os, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CODER = ROOT / "coder"


def run(cmd, t=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=t)
        return (r.stdout + r.stderr).strip()
    except Exception as e:
        return ""


def sec(name):
    print(f"\n== {name} ==")


m = {}

sec("GPU")
gpus = []
for card in sorted(glob.glob("/sys/class/drm/card[0-9]")):
    d = Path(card) / "device"
    try:
        vendor = (d / "vendor").read_text().strip()
        tot = int((d / "mem_info_vram_total").read_text()) // 2**20 if (d / "mem_info_vram_total").exists() else None
        used = int((d / "mem_info_vram_used").read_text()) // 2**20 if (d / "mem_info_vram_used").exists() else None
    except Exception:
        continue
    gpus.append({"card": Path(card).name, "vendor": vendor, "vram_mb": tot, "vram_used_mb": used})
    print(f"{Path(card).name}: vendor={vendor} vram_total={tot}MB used={used}MB")
lspci = [l for l in run(["lspci"]).splitlines() if "VGA" in l or "Display" in l or "3D" in l]
print("\n".join(lspci) or "lspci: none")
m["gpus"] = len(gpus)
m["vram_total_mb"] = sum(g["vram_mb"] or 0 for g in gpus)

sec("Driver / ROCm / Vulkan")
for label, cmd in [("rocm-smi", ["rocm-smi", "--showproductname"]), ("hipcc", ["hipcc", "--version"]),
                   ("vulkaninfo", ["vulkaninfo", "--summary"]), ("nvidia-smi", ["nvidia-smi", "-L"])]:
    if shutil.which(cmd[0]):
        out = run(cmd)
        print(f"[{label}]\n" + "\n".join(out.splitlines()[:12]))
        m[f"has_{label.replace('-', '_')}"] = True
    else:
        print(f"[{label}] not installed")
        m[f"has_{label.replace('-', '_')}"] = False
print("kernel:", run(["uname", "-r"]))
print("amdgpu module:", run(["modinfo", "-F", "version", "amdgpu"]) or "n/a")

sec("llama.cpp")
found = []
for pat in [str(CODER / "**/llama-server"), str(CODER / "**/llama-cli"), str(CODER / "**/libllama*.so"),
            str(CODER / "**/libggml-*.so"), str(ROOT / "**/llama-server")]:
    for p in glob.glob(pat, recursive=True):
        if "node_modules" not in p and p not in found:
            found.append(p)
for p in found[:30]:
    print(p)
backends = sorted({Path(p).name.replace("libggml-", "").split(".")[0] for p in found if "libggml-" in Path(p).name})
for w in ("llama-server", "llama-cli"):
    if shutil.which(w):
        print(f"{w} on PATH: {shutil.which(w)}")
print("backends seen:", backends or "unknown")
m["llama_binaries"] = len(found)
m["llama_backends"] = backends

sec("GGUF models")
total = 0
ms = []
for p in sorted((CODER / "models").glob("**/*.gguf")) if (CODER / "models").exists() else []:
    sz = p.stat().st_size
    total += sz
    ms.append(p.name)
    print(f"{p.name}  {sz / 2**30:.2f} GiB")
m["gguf_count"] = len(ms)
m["gguf_total_gib"] = round(total / 2**30, 1)

sec("Disk / RAM")
du = shutil.disk_usage(ROOT)
print(f"disk free {du.free / 2**30:.0f} GiB of {du.total / 2**30:.0f} GiB")
mem = {}
for line in open("/proc/meminfo"):
    k, v = line.split(":")
    mem[k] = int(v.split()[0]) // 1024
print(f"RAM total {mem['MemTotal']} MB, available {mem['MemAvailable']} MB, swap {mem['SwapTotal']} MB")
print("CPU:", os.cpu_count(), "threads;", next((l.split(":")[1].strip() for l in open("/proc/cpuinfo") if "model name" in l), "?"))
m.update(disk_free_gib=round(du.free / 2**30), ram_total_mb=mem["MemTotal"], ram_avail_mb=mem["MemAvailable"], cpu_threads=os.cpu_count())

sec("Python")
print("python", sys.version.split()[0])
for mod in ("torch", "transformers", "peft", "bitsandbytes", "numpy"):
    out = run([sys.executable, "-c", f"import {mod};print(getattr({mod},'__version__','?'))"], 60)
    v = out.splitlines()[-1] if out and "Error" not in out else None
    print(f"{mod}: {v or 'not installed'}")
    m[mod] = v
t = run([sys.executable, "-c", "import torch;print(torch.cuda.is_available(), getattr(torch.version,'hip',None))"], 60)
if t and "Error" not in t:
    print("torch cuda/hip available, hip:", t.splitlines()[-1])
    m["torch_gpu"] = t.splitlines()[-1]
m["python"] = sys.version.split()[0]

print("METRICS_JSON " + json.dumps(m))
