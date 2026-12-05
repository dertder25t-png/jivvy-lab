"""Background sampler for run telemetry: GPU busy %, VRAM and the generation server's host RAM.

The AMD card is found by scanning /sys/class/drm/card*/device (vendor 0x1002 with gpu_busy_percent and
mem_info_vram_used present). If several AMD devices exist (iGPU + eGPU) the one with the most VRAM is used, and
describe() reports its PCI device id / VRAM total so a run log shows which card was sampled (RX 6700 XT = 0x73df, 12 GB).
Samples every 0.5 s in a daemon thread; window(t0, t1) returns the stats for one task.
"""
import subprocess
import threading
import time
from pathlib import Path

_RX6700XT_IDS = {"0x73df"}
WARN_HOST_MB = 3500   # sc-gen runs with MemoryMax=4G: warn well before the cap (then fall back to CRAM=0)


def _read(p: Path):
    try:
        return p.read_text().strip()
    except OSError:
        return None


def find_amd_gpu():
    """-> dict(path, device_id, vram_total_mb) of the AMD card with the most VRAM, or None."""
    best = None
    for c in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        if "-" in c.name:   # connectors (card0-DP-1, ...)
            continue
        d = c / "device"
        if _read(d / "vendor") != "0x1002" or not (d / "gpu_busy_percent").exists() or not (d / "mem_info_vram_used").exists():
            continue
        total = int(_read(d / "mem_info_vram_total") or 0) // 2**20
        if best is None or total > best["vram_total_mb"]:
            best = dict(path=str(d), card=c.name, device_id=_read(d / "device"), vram_total_mb=total)
    return best


def _server_cgroup_mem():
    try:
        cg = subprocess.run(["systemctl", "--user", "show", "sc-gen", "-p", "ControlGroup", "--value"],
                            capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    f = Path("/sys/fs/cgroup") / cg.lstrip("/") / "memory.current"
    return f if cg and f.exists() else None


class Sampler:
    def __init__(self, period=0.5):
        self.gpu, self.period = find_amd_gpu(), period
        self.mem_file = _server_cgroup_mem()
        self.samples, self.lock, self.stop = [], threading.Lock(), False
        self.warned = False
        if self.gpu:
            threading.Thread(target=self._loop, daemon=True).start()

    def describe(self) -> str:
        if not self.gpu:
            return "telemetry: no AMD GPU found"
        ok = self.gpu["device_id"] in _RX6700XT_IDS
        return (f"telemetry: {self.gpu['card']} device {self.gpu['device_id']} vram {self.gpu['vram_total_mb']} MB"
                f"{' (RX 6700 XT)' if ok else ' (NOT the expected RX 6700 XT 0x73df)'}; server host-RAM "
                f"{'sampled' if self.mem_file else 'not sampled'}")

    def _loop(self):
        d = Path(self.gpu["path"])
        while not self.stop:
            busy, used = _read(d / "gpu_busy_percent"), _read(d / "mem_info_vram_used")
            mem = _read(self.mem_file) if self.mem_file else None
            stat = _read(self.mem_file.with_name("memory.stat")) if self.mem_file else None
            anon = next((int(l.split()[1]) // 2**20 for l in (stat or "").splitlines() if l.startswith("anon ")), None)
            row = (time.time(), int(busy or 0), int(used or 0) // 2**20, int(mem) // 2**20 if mem else None, anon)
            with self.lock:
                self.samples.append(row)
            if row[4] and row[4] > WARN_HOST_MB and not self.warned:   # anon only: file cache is reclaimable
                self.warned = True
                print(f"WARNING: sc-gen host RAM (anon) {row[4]} MB > {WARN_HOST_MB} MB (cap 4096): fall back to CRAM=0", flush=True)
            time.sleep(self.period)

    def window(self, t0: float, t1: float) -> dict:
        with self.lock:
            rows = [r for r in self.samples if t0 <= r[0] <= t1]
        if not rows:
            return {}
        mem = [r[3] for r in rows if r[3] is not None]
        return dict(gpu_util_mean=round(sum(r[1] for r in rows) / len(rows), 1), gpu_util_max=max(r[1] for r in rows),
                    vram_peak_mb=max(r[2] for r in rows), host_mb_peak=max(mem) if mem else None,
                    host_anon_mb_peak=max((r[4] for r in rows if r[4] is not None), default=None), n_samples=len(rows))


_S = None


def get() -> Sampler:
    global _S
    if _S is None:
        _S = Sampler()
    return _S
