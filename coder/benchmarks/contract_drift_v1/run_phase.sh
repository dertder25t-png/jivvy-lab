#!/bin/bash
cd "$(dirname "$0")"
PY=../../.venv/bin/python
$PY run_baseline.py --k 8 --only t6,t7,t8,t9,t10 --out results/baseline_v2_hard.jsonl > results/baseline_v2_hard.log 2>&1
$PY run_baseline.py --k 4 --tasks-dir train_tasks --out results/train_screen_k4.jsonl > results/train_screen_k4.log 2>&1
