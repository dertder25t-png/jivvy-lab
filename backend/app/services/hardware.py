from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _read_int(path: Path) -> int | None:
    val = _read_text(path)
    if val is None:
        return None
    try:
        return int(val)
    except ValueError:
        return None


def get_ram_info() -> dict[str, Any]:
    meminfo = _read_text(Path("/proc/meminfo")) or ""
    values: dict[str, int] = {}
    for line in meminfo.splitlines():
        parts = line.split(":")
        if len(parts) != 2:
            continue
        key = parts[0].strip()
        num_str = parts[1].strip().split()[0]
        try:
            values[key] = int(num_str)  # KiB
        except ValueError:
            pass
    total_mb = round(values.get("MemTotal", 0) / 1024, 1)
    avail_mb = round(values.get("MemAvailable", 0) / 1024, 1)
    used_mb = round(max(0.0, total_mb - avail_mb), 1)
    pct = round((used_mb / total_mb) * 100, 1) if total_mb > 0 else 0.0
    return {
        "total_mb": total_mb,
        "used_mb": used_mb,
        "available_mb": avail_mb,
        "percent": pct,
    }


def get_cpu_info() -> dict[str, Any]:
    load_str = _read_text(Path("/proc/loadavg")) or "0 0 0"
    parts = load_str.split()
    load_1m = float(parts[0]) if len(parts) > 0 else 0.0
    load_5m = float(parts[1]) if len(parts) > 1 else 0.0
    cores = os.cpu_count() or 1
    cpu_pct = round(min(100.0, (load_1m / cores) * 100.0), 1)
    return {
        "cores": cores,
        "load_1m": load_1m,
        "load_5m": load_5m,
        "percent_est": cpu_pct,
    }


def get_temperatures() -> dict[str, float]:
    temps: dict[str, float] = {}
    hwmon_root = Path("/sys/class/hwmon")
    if not hwmon_root.exists():
        return temps
    for hw in sorted(hwmon_root.iterdir()):
        name = _read_text(hw / "name")
        if not name:
            continue
        if name not in {"coretemp", "k10temp", "amdgpu", "nvme", "acpitz"}:
            continue
        readings: list[float] = []
        for temp_file in hw.glob("temp*_input"):
            raw = _read_int(temp_file)
            if raw is not None and raw > 0:
                readings.append(round(raw / 1000.0, 1))
            if name == "amdgpu":
                # Per-sensor detail (edge / junction / mem) — each has its own rated limit.
                label = (_read_text(Path(str(temp_file).replace("_input", "_label"))) or temp_file.stem).lower()
                if raw is not None and raw > 0:
                    temps[f"amdgpu_{label}"] = round(raw / 1000.0, 1)
        if readings:
            temps[name] = max(readings)
    # Headline GPU temperature = 'edge' (what system monitors show). Hot spot / VRAM stay
    # available as amdgpu_junction / amdgpu_mem; the watchdog checks each against its own limit.
    if "amdgpu_edge" in temps:
        temps["amdgpu"] = temps["amdgpu_edge"]
    return temps


# Fallback rated limits (°C) if the driver doesn't expose tempN_crit.
_GPU_CRIT_DEFAULTS = {"edge": 100.0, "junction": 110.0, "mem": 108.0}


def get_gpu_thermal_headroom() -> list[dict[str, float | str]]:
    """Each amdgpu sensor with its temperature, rated critical limit and headroom (crit - temp)."""
    out: list[dict[str, float | str]] = []
    hwmon_root = Path("/sys/class/hwmon")
    if not hwmon_root.exists():
        return out
    for hw in sorted(hwmon_root.iterdir()):
        if _read_text(hw / "name") != "amdgpu":
            continue
        for temp_file in hw.glob("temp*_input"):
            raw = _read_int(temp_file)
            if raw is None or raw <= 0:
                continue
            base = str(temp_file)[: -len("_input")]
            label = (_read_text(Path(base + "_label")) or temp_file.stem).lower()
            crit_raw = _read_int(Path(base + "_crit"))
            crit = round(crit_raw / 1000.0, 1) if crit_raw and 0 < crit_raw < 200000 else _GPU_CRIT_DEFAULTS.get(label, 100.0)
            temp = round(raw / 1000.0, 1)
            out.append({"sensor": label, "temp": temp, "crit": crit, "headroom": round(crit - temp, 1)})
    return out


def get_amd_egpu_status() -> dict[str, Any]:
    """Detect AMD eGPU via sysfs using the same PCI vendor/class rules as egpu-run/egpu-recover."""
    pci_root = Path("/sys/bus/pci/devices")
    if not pci_root.exists():
        return {"present": False, "bound": False, "status": "unavailable"}

    for dev in sorted(pci_root.iterdir()):
        vendor = _read_text(dev / "vendor")
        cls = _read_text(dev / "class") or ""
        if vendor != "0x1002" or not cls.startswith(("0x0300", "0x0301", "0x0302")):
            continue
        addr = dev.name
        device_id = (_read_text(dev / "device") or "").removeprefix("0x")
        driver_link = dev / "driver"
        driver = driver_link.resolve().name if driver_link.exists() else None
        bound = driver == "amdgpu"

        vram_total_b = _read_int(dev / "mem_info_vram_total") or 0
        vram_used_b = _read_int(dev / "mem_info_vram_used") or 0
        gpu_busy = _read_int(dev / "gpu_busy_percent")

        vram_total_mb = round(vram_total_b / (1024 * 1024), 1)
        vram_used_mb = round(vram_used_b / (1024 * 1024), 1)
        vram_pct = round((vram_used_mb / vram_total_mb) * 100, 1) if vram_total_mb > 0 else 0.0

        return {
            "present": True,
            "bound": bound,
            "status": "ready" if bound else "unbound",
            "pci_addr": addr,
            "device_id": device_id,
            "driver": driver or "none",
            "gpu_busy_percent": gpu_busy,
            "vram_total_mb": vram_total_mb,
            "vram_used_mb": vram_used_mb,
            "vram_percent": vram_pct,
        }

    return {
        "present": False,
        "bound": False,
        "status": "disconnected",
        "pci_addr": None,
        "device_id": None,
        "driver": None,
        "gpu_busy_percent": None,
        "vram_total_mb": 0.0,
        "vram_used_mb": 0.0,
        "vram_percent": 0.0,
    }


def get_telemetry_snapshot() -> dict[str, Any]:
    temps = get_temperatures()
    egpu = get_amd_egpu_status()
    return {
        "ram": get_ram_info(),
        "cpu": get_cpu_info(),
        "temps": temps,
        "egpu": egpu,
    }


def read_log_tail(path: Path, tail_lines: int = 10, max_bytes: int = 64 * 1024) -> str:
    """Last `tail_lines` lines of a file, reading at most `max_bytes` from its end (logs can be huge)."""
    with path.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - max_bytes))
        data = fh.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    if size > max_bytes and lines:
        lines = lines[1:]  # first line is probably partial
    return "\n".join(lines[-tail_lines:])


def get_active_run_logs(experiments: list[dict[str, Any]], tail_lines: int = 10) -> list[dict[str, Any]]:
    """Collect compact log tails for active/running experiments for SSE batching."""
    logs: list[dict[str, Any]] = []
    for exp in experiments:
        lp = exp.get("log_path") or ""
        tail = ""
        if lp:
            p = Path(lp)
            if p.exists() and p.is_file():
                try:
                    tail = read_log_tail(p, tail_lines)
                except OSError:
                    tail = ""
        logs.append({
            "experiment_id": exp.get("id"),
            "title": exp.get("title", ""),
            "status": exp.get("status", ""),
            "tail": tail,
        })
    return logs


def run_egpu_recover() -> dict[str, Any]:
    script = shutil.which("egpu-recover")
    if not script:
        return {"ok": False, "output": "egpu-recover not found"}
    proc = subprocess.run([script], capture_output=True, text=True, timeout=20)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "output": (proc.stdout + "\n" + proc.stderr).strip(),
    }


def run_egpu_unplug(force: bool = False) -> dict[str, Any]:
    script = shutil.which("egpu-unplug")
    if not script:
        return {"ok": False, "output": "egpu-unplug not found"}
    cmd = [script] + (["--force"] if force else [])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "output": (proc.stdout + "\n" + proc.stderr).strip(),
    }
