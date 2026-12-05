# Overnight Lab report, 2026-12-04 23:25 to 2026-12-05 morning

Branch `research/overnight-20261204` (local only, not pushed).

## Action needed first: reboot the laptop
The QLoRA process from #44 (PID 260679) was killed by the kernel for running out of memory, but is stuck inside the AMD GPU driver (state `D`, `kfd_queue_release_buffers`). At 09:17 it still held 7.8 GB of GPU memory, and the machine had about 0.4 GB of RAM available with swap full. About 20 GB of RAM is not accounted for by running processes and is most likely held by the same stuck process. A normal kill cannot end it. `sc-gen` was left stopped on purpose.

After rebooting:
```
cd /home/caleb/Documents/jivvy/coder && KV_CACHE_QUANT=0 setup/arm_server.sh gemma4-mtp
```

## Service and Lab health
| Item | Verdict |
|---|---|
| `jivvy-lab.service` | Running and healthy at 09:17, but **not continuous**: the out-of-memory kill took it down at 00:54; systemd restarted it at 00:55:47 |
| `sc-gen` | **Stopped** (see above) |
| Lab tests | 30 passed at Phase 0; 32 passed with the long-turn change |
| StreamCoder tests | 42 passed, 1 failed (embedding server offline) |
| Telemetry | HTTP and WebSocket worked; GPU memory and busy % read correctly |
| ROCm check | Needs `HSA_OVERRIDE_GFX_VERSION=10.3.0`, otherwise fails with `HIP invalid device function` |
| Live logs, metrics to SQLite and `state.json` | Worked (#42, #43) |
| Bulk export | Valid (checked after #42) |
| Importer | **Failed** the no-duplicates check |
| Cancel and recovery | **Not tested as planned** |
| Sleep protection | Idle sleep was not blocked before the run. A temporary 9 h blocker was added; it is no longer active |
| Long chat turns | New: 12 h per turn, 20 min silence limit, sleep blocked while work runs. One real turn passed 36 minutes |

## Lab bugs found
1. Experiments and chat agents run inside the Lab service with no memory limit, so one experiment running out of memory took down the whole Lab.
2. After that restart, #44 stayed "running" until the watchdog cancelled it at its 1800 s budget (01:20). Nothing checks for dead experiments at startup.
3. That cancel marked the experiment cancelled, but the stuck process and its GPU memory remained.
4. The importer duplicates runs launched from the Lab: on a database copy it added 4 duplicate rows (a second sync added none). The real database was not synced.
5. `.venv/bin/pytest tests/test_lab.py` fails to import `backend`; `.venv/bin/python -m pytest` works.
6. The installed service uses `--reload` (the file in `deploy/` does not), so editing `backend/` restarts the Lab and ends the running chat turn.
7. `coder/setup/gen_server.sh` now compresses the KV cache (`q8_0`) by default, and the `gemma4-mtp` arm does not override it. These runs used `KV_CACHE_QUANT=0`.
8. A failed unit for the old folder name (`Jivvy ai reaserch/run_lab.sh`) is still registered.

## Security check needed
A `cloudflared` tunnel is running and the Lab log showed requests from a public IP. No login check was seen in `backend/app/main.py` (only a quick search). The Lab can start agents with full command access. Confirm the tunnel is protected by Cloudflare Access, or stop it. The tunnel configuration was not inspected.

## Benchmarks (Gemma 4 12B QAT q4_0 + MTP, Vulkan)
| Run | Tasks | Pass | Easy | Hard | TS | React | Node | Model s/task | tok/s | Peak VRAM MB |
|---|---|---|---|---|---|---|---|---|---|---|
| #32 plain (12-02) | 100 | 63% | 80% | 37.5% | 68.6% | 71.4% | 46.7% | 14.33 | 60.4 | 7908 |
| Night 4 #34 think-inspect | 100 | 70% | 86.7% | 45% | 71.4% | 80% | 56.7% | 68.55 | 56.9 | 8052 |
| #40 cond-think768 | 25 | 64% | 86.7% | 30% | 66.7% | 87.5% | 37.5% | 26.5 | 41.3 | 7872 |
| #42 plain control | 25 | 64% | 86.7% | 30% | 66.7% | 87.5% | 37.5% | 15.59 | 54.6 | 7883 |
| #43 plain baseline | 100 | 63% | 80% | 37.5% | 68.6% | 71.4% | 46.7% | 14.99 | 57.7 | 7887 |

- #43: harness 4.36 s, wall 19.36 s per task, decode 66.2 tok/s. Failures: 19 type errors, 17 test failures, 1 timeout.
- #42: harness 12.46 s, wall 28.08 s, decode 60.6 tok/s.
- #43 passed exactly the same 100-task set as #32. #34 passes 7 more in total (11 it alone passes, 4 only the plain run passes), at about 4.6 times the model time.
- Slowdown: on the same 25 tasks, #42 ran at 54.6 tok/s against 29.5 (#41, same server settings) and 41.3 (#40). Mode and code do not explain it. Something on the laptop in the evening is the likely reason, not proven.
- Backend: Vulkan chosen over ROCm (#39: 14/25, 34 s, 37 tok/s).

## QLoRA and interrupt verdict
- Pre-checks passed: torch 2.9.1+rocm6.4, transformers 5.26.0, peft 0.22.0, bitsandbytes 0.50.2; a tiny 4-bit layer ran forward and backward on the RX 6700 XT; no overlap between the 8 synthetic tasks and the evaluation set.
- `google/gemma-4-12B-it` is public; it was downloaded without a login (23 GB, now in the Hugging Face cache).
- **Run A (#44) failed.** The kernel killed it at 00:54 with about 20.4 GB of its own RAM in use, with weight loading at about 78%. No training step, so there are no loss or step-time numbers. No adapter was saved.
- **Run B was not run:** the machine was stuck, and by the time work resumed (09:17) the 05:25 cut-off for GPU jobs had passed. The substitute cancel test was not run either.
- Launching Run A without a memory limit or a host-RAM check was a mistake in how this run was carried out.
- Before retrying: reboot; stop other large memory users (`hub-laya.service` holds about 4 GB); run training in its own unit with a memory cap so it cannot take the Lab down; find out why loading needs so much host RAM.

## Node.js failure taxonomy (from #43; 16 of 30 failed)
Full audit: [NODE_FAILURE_AUDIT.md](NODE_FAILURE_AUDIT.md). 10 failed tests, 6 failed type checks. Top runtime patterns:
1. Async bookkeeping drifts (limits, counters, recency order): 3.
2. Error or alternate paths break what the caller expects: 3.
3. Caller-supplied timers or cancel signals ignored or checked too late: 2.

## Recommended next step
1. Reboot, start `sc-gen`, and check the tunnel.
2. Give experiments their own memory-capped unit, and mark orphaned experiments failed at Lab startup.
3. Then fix the importer duplicates and retry QLoRA Run A under the cap.
4. For accuracy, build the next synthetic Node.js batch from the three patterns above.
