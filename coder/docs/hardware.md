# Hardware notes: Framework + RX 6700 XT eGPU on Kubuntu

## The card
- RX 6700 XT: 12 GB VRAM, RDNA2 (chip id `gfx1031`).
- ROCm doesn't officially support it. It usually works with
  `export HSA_OVERRIDE_GFX_VERSION=10.3.0`, but that can break between versions.
- **Start with llama.cpp's Vulkan backend.** It uses the normal Mesa (RADV) driver,
  needs no ROCm and is often about as fast on RDNA2. Try ROCm later only if you want to compare.

## The eGPU link
- Thunderbolt/USB4 carries roughly 3–4 GB/s at best, versus 380+ GB/s inside the card.
- Loading a 4.5 GB model takes a couple of seconds, so load it once at startup.
- Once the model is in VRAM, generation speed is barely affected by the cable.
- Swapping a LoRA adapter (~20–150 MB) or sending text is cheap. That's why the design streams those.
- Check the link is working: `boltctl list` (authorized) and `vulkaninfo --summary` (card shows up).

## VRAM budget (12 GB)
| Thing | Approx. size |
|---|---|
| 7B coder, Q4_K_M | ~4.5 GB |
| 14B coder, Q4_K_M | ~9 GB |
| 0.5B draft model, Q8 | ~0.5 GB |
| KV cache, 8k context, q8_0 | ~0.5–1 GB (7B) |
| 2–3 LoRA adapters | ~0.1–0.4 GB |

So 7B + draft + adapters + long context fits easily, and plain 14B fits for comparison runs.
Both at once doesn't fit, so run them one at a time.

## Models to try (check for newer versions first)
- Main: a 7B coder instruct model in GGUF, e.g. Qwen2.5-Coder-7B-Instruct Q4_K_M.
- Comparison: the 14B version of the same family.
- Draft for speculative decoding: the 0.5B version of the same family (must share the tokenizer).

## Measured speed (llama-bench)
2026-11-26, llama.cpp `0ac39e4`, Vulkan, `-ngl 99 -dev Vulkan1 -r 3`, defaults pp512 / tg128.
Vulkan0 is the laptop's Intel Arc B390 iGPU. Always pass `--device Vulkan1` (the 6700 XT),
or llama.cpp splits layers across both GPUs.

| Model (Qwen2.5-Coder Instruct) | File size | Prompt pp512 (tok/s) | Generate tg128 (tok/s) |
|---|---:|---:|---:|
| 0.5B Q8_0 (draft) | 639 MiB | 7723.8 ± 11.2 | 165.1 ± 8.1 |
| 7B Q4_K_M | 4.36 GiB | 789.1 ± 1.1 | 43.0 ± 0.3 |
| 14B Q4_K_M | 8.37 GiB | 396.0 ± 0.0 | 23.4 ± 0.1 |

## Running llama-server (always inside the memory fence)
Everything runs in the systemd user slice `streamcoder.slice` (setup/streamcoder.slice): 16G hard cap,
no swap. Inside it: coder server `sc-gen` 6G, embed server `sc-embed` 2G, each eval/tool job 8G.
Python entry points (src.eval, tools/*.py) re-run themselves inside the fence (src/guard.py) and refuse
to run uncapped. tsc/vitest: at most 3 at once, 4 vitest workers each, node heap 1.5G (src/eval.py, evalkit/vitest.config.ts).
```bash
setup/gen_server.sh                                   # 7B on Vulkan1, port 8080, -lm dio, -cram 512, f16 KV, -fa on
setup/gen_server.sh qwen2.5-coder-14b-instruct-q4_k_m.gguf
setup/embed_server.sh                                 # CPU embeddings, port 8081
systemctl --user status streamcoder.slice             # memory use vs caps
systemctl --user stop streamcoder.slice               # kill switch: stops every StreamCoder process
```
Measured 2026-12-01: 7B server ~90 MB real + ~4.5 GB reclaimable file cache; `--reference` run peaked
at 4.9 GB for the whole fence. A job that passes its cap is killed alone (tested).

**Fence cost (2026-12-01).** llama-bench 7B, same build `0ac39e4`, `-r 3`, run inside the fence:
| Load mode | pp512 (tok/s) | tg128 (tok/s) |
|---|---:|---:|
| auto (mmap) | 1066.3 ± 1.2 | 63.3 ± 1.4 |
| dio (gen_server.sh) | 1068.4 ± 2.4 | 63.2 ± 0.6 |
`-lm dio` costs nothing. Both are faster than the 2026-11-26 table above on the same build, so that
jump is not from dio (cause not measured). Re-bench before quoting speed numbers.

`--tdd --tdd-fast` timing, 5 tasks (ts-04, ts-10, react-02, react-08, node-02), diagnostic only:
| Setting | sec/task | llm | tsc | vitest |
|---|---:|---:|---:|---:|
| old (no job limit, 15 vitest workers) | 19.3 | 16.9 | 1.1 | 1.3 |
| 3 jobs × 2 workers | 22.0 | 17.9 | 1.1 | 2.9 |
| 3 jobs × 4 workers (default) | 19.9 | 17.0 | 1.1 | 1.8 |
The eval job peaked at 0.5 GB of its 8 GB cap with 4 workers. Pass counts across these arms (1–3 of 5)
differ from run to run even with seeds: llama-server's parallel slots are not bit-deterministic.
Flag names change between llama.cpp versions. Check `llama-server --help` if one fails.

## Training reality check
Fine-tuning a 7B (QLoRA) on a 12 GB AMD card is possible but fiddly, because many
training tools assume NVIDIA. Options:
1. Phases 2–5 need no training at all except the CPU router. Do these first.
2. Train LoRA adapters on a 1.5B model locally to learn the process.
3. Rent a cloud GPU for an hour or two to train 7B adapters, then run them locally.

## Speed check after the slow run 19 (2026-11-26)

Run 19 (stream, export check) ran at 21–27 tok/s instead of the usual ~36. Run 18's second half had
already slowed (36.5 -> 32.4 tok/s). llama-bench, 7B Q4_K_M, Vulkan1, 3 reps:

| Condition | pp512 t/s | tg128 t/s |
|---|---|---|
| Embedding server stopped | 769 | 42.2 |
| Embedding server running, idle | 787 | 42.9 |
| Embedding server busy (embedding loop) | 784 | 42.6 |

- The embedding server is **not** the cause (<1% effect), so its thread count (-t 8) stays as it is.
- Power: ACPI platform profile `performance`, CPU governor `powersave` with EPP `balance_performance`,
  on AC power. GPU power level `auto`. (`powerprofilesctl` isn't installed.)
- Temps: GPU junction 50–63 °C (fine). CPU package 67 °C idle, 90 °C under the embedding load.
- No amdgpu, Thunderbolt or thermal messages in the kernel log for that time.
- Likely cause: a temporary slowdown during that session (heat, or other load on the laptop). It
  could not be reproduced. Guard: the run script now records a quick tg128 bench before each eval, so a
  slow machine shows up before the numbers get blamed on a change.

**llama-server RAM prompt cache (2026-12-01).** This build keeps a prompt cache in host RAM, 8 GB by default
(`--cache-ram`). It grew llama-server from ~90 MB to 6.3 GB during a --tdd run until the fence killed it
(likely also the 2026-11-27 crash). gen_server.sh passes `-cram 0`: 19 tdd tasks afterwards, server memory
84 → 90 MB, flat. src/eval.py now aborts a run (no stats row) if the server stops answering.

**KV cache type (2026-12-01).** llama-bench 7B, `-fa 1 -lm dio -r 3`, generation tok/s:
| KV cache K/V | tg128 | tg128 @ 2048 ctx | pp512 |
|---|---:|---:|---:|
| f16 / f16 (now default) | 58.6 ± 0.4 | 56.7 ± 1.7 | 1004 |
| q8_0 / q8_0 (old) | 56.2 ± 0.1 | 54.7 ± 0.4 | 1002 |
Flash Attention off (f16): 57.2 / 53.7, so `-fa on`. The "Flash Attention over K/V rows is assigned to device
CPU" warning appears with both KV types; the next log line says that fused op is unsupported and "set to
disabled", so no attention runs on the CPU. The ~63 tok/s readings earlier today are from a different
session/clock state; compare only within one table.
Self-test vitest (src/tdd.py): 15 s per test file; on a batch timeout each candidate re-runs alone and only
hanging ones fail. Hidden grading keeps 6 × eval.timeout_seconds (120 s).

**Prompt-cache size A/B (2026-12-01, 5 tasks ts-04/ts-10/react-02/react-08/node-02, `--tdd --tdd-fast`, f16 KV):**
| --cache-ram | llm s/task | tsc | vitest | pass | server RAM after |
|---|---:|---:|---:|---|---:|
| 0 (off) | 19.5 | 1.1 | 1.9 | 2/5 | 85 MB |
| 512 MB (now default) | 16.6 | 1.1 | 1.8 | 2/5 | 608 MB |
The cache reuses the shared prompt across a task's candidate and self-test requests, so turning it off cost
~3 s/task. 512 MB keeps that gain with a bounded footprint, well inside sc-gen's 4 GB cap.
