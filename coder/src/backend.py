"""Which backend the running llama-server really uses (read from its own command line and /props),
so a run can never be labelled ROCm while a Vulkan server answers it."""
import json
import subprocess
import urllib.request
from pathlib import Path

from .config import cfg


def _server_argv(port: str) -> list:
    for f in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            argv = f.read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        if argv and argv[0].endswith("llama-server") and "--port" in argv[:-1] and argv[argv.index("--port") + 1] == port:
            return argv
    return []


def info(model_key: str) -> dict:
    base = cfg()["models"][model_key]["url"].rsplit("/v1", 1)[0]
    argv = _server_argv(base.rsplit(":", 1)[1])
    device = argv[argv.index("--device") + 1] if "--device" in argv[:-1] else None
    name = next((b for b in ("rocm", "vulkan") if (device or "").lower().startswith(b)), "unknown")
    try:
        with urllib.request.urlopen(f"{base}/props", timeout=10) as r:
            build = json.load(r).get("build_info")
    except (OSError, ValueError):
        build = None
    rocm = None
    if name == "rocm":
        try:
            rocm = Path("/opt/rocm/.info/version").read_text().strip()
        except OSError:
            # Ubuntu's packaged ROCm has no /opt/rocm; ask the package manager instead.
            try:
                rocm = subprocess.run(["dpkg-query", "-W", "-f=${Version}", "libamdhip64-dev"],
                                      capture_output=True, text=True, timeout=10).stdout.strip() or None
            except (OSError, subprocess.SubprocessError):
                pass
    return dict(backend=name, device=device, llama_cpp=build, rocm_version=rocm)
