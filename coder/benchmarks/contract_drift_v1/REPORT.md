# contract_drift_v1 reports (gemma4 12B, temp 0.7)

## Held-out t1-t10 (k=8; baseline_v2.jsonl + baseline_v2_hard.jsonl)
```
task                    n   p@1   p@k       parse_fail any_escape_hatch         tsc_fail      act_warning          timeout      vitest_fail  pass  med_s  med_tok
t10_msw_retry_backoff   8  0.50  1.00                0                0                4                0                0                0     4   16.6      782
t1_union_exhaustive     8  0.62  1.00                0                0                3                0                0                0     5   34.9      654
t2_branded_id           8  0.75  1.00                0                0                2                0                0                0     6   52.1      670
t3_search_race          8  0.88  1.00                0                0                1                0                0                0     7   34.9      405
t4_polling_stale        8  1.00  1.00                0                0                0                0                0                0     8   34.9      348
t5_error_retry          8  0.00  0.00                0                5                3                0                0                0     0   44.6      627
t6_unknown_json_parse   8  0.00  0.00                0                1                7                0                0                0     0   15.7      822
t7_value_vs_type_import  8  0.12  1.00                0                0                7                0                0                0     1   18.2      926
t8_nested_union_drift   8  1.00  1.00                0                0                0                0                0                0     8   20.8     1198
t9_generic_hook_contract  8  0.62  1.00                0                1                2                0                0                0     5   18.0      902
```

## train_tasks k=4 screen (train_screen_k4.jsonl)
```
task                         pass  parse_fa any_esca tsc_fail act_warn  timeout vitest_f   reward_spread
b1_recipe_ingredient         0/4          0        0        4        0        0        0   [0.0]
b2_booking_room              4/4          0        0        0        0        0        0   [1.1]
b3_account_iban              4/4          0        0        0        0        0        0   [1.1]
b4_coupon_code               3/4          0        0        1        0        0        0   [0.0, 1.1]
b5_sensor_device             4/4          0        0        0        0        0        0   [1.0, 1.1]
b6_course_student            4/4          0        0        0        0        0        0   [1.1]
d1_vehicle_telemetry         4/4          0        0        0        0        0        0   [1.1]
d2_subscription_changes      4/4          0        0        0        0        0        0   [1.1]
d3_chat_message_kinds        4/4          0        0        0        0        0        0   [1.1]
d4_form_field_kinds          4/4          0        0        0        0        0        0   [1.1]
d5_menu_entry_kinds          3/4          0        0        1        0        0        0   [0.0, 1.1]
d6_media_player_commands     4/4          0        0        0        0        0        0   [1.1]
h1_stock_quote_race          2/4          0        0        2        0        0        0   [0.0, 1.1]
h2_presence_interval         0/4          0        3        1        0        0        0   [0.0]
h3_metrics_unmount           0/4          0        0        4        0        0        0   [0.0]
h4_place_autocomplete        2/4          0        0        1        0        0        1   [0.0, 0.25, 1.1]
h5_job_progress_poll         1/4          0        3        0        0        0        0   [0.0, 1.1]
h6_notes_autosave            1/4          0        1        0        0        0        2   [0.0, 0.25, 1.1]
u1_shipment_guard            4/4          0        0        0        0        0        0   [1.0, 1.1]
u2_invoice_instanceof        3/4          0        0        1        0        0        0   [0.0, 1.1]
u3_sensor_unknown_error      4/4          0        0        0        0        0        0   [1.1]
u4_playlist_status_retry     0/4          0        0        4        0        0        0   [0.0]
u5_library_parse_errors      0/4          0        0        4        0        0        0   [0.0]
u6_recipe_submit_errors      0/4          0        2        2        0        0        0   [0.0]

GRPO band (1..k-1 passes): 7  | 0/k too hard: 6  | k/k saturated: 11  (of 24 tasks)
band tasks: ['b4_coupon_code', 'd5_menu_entry_kinds', 'h1_stock_quote_race', 'h4_place_autocomplete', 'h5_job_progress_poll', 'h6_notes_autosave', 'u2_invoice_instanceof']
too hard: ['b1_recipe_ingredient', 'h2_presence_interval', 'h3_metrics_unmount', 'u4_playlist_status_retry', 'u5_library_parse_errors', 'u6_recipe_submit_errors']
saturated: ['b2_booking_room', 'b3_account_iban', 'b5_sensor_device', 'b6_course_student', 'd1_vehicle_telemetry', 'd2_subscription_changes', 'd3_chat_message_kinds', 'd4_form_field_kinds', 'd6_media_player_commands', 'u1_shipment_guard', 'u3_sensor_unknown_error']
failure buckets over 96 samples: {'parse_fail': 0, 'any_escape_hatch': 9, 'tsc_fail': 25, 'act_warning': 0, 'timeout': 0, 'vitest_fail': 3, 'pass': 59}
group b: pass 19/24
group d: pass 23/24
group h: pass 6/24
group u: pass 11/24
```

Notes: t1-t5 frozen; results/baseline.jsonl is the pre-parser-fix run (parse-contaminated); archive/rft_winners_pre_parserfix.jsonl must not be trained on. Shared-identifier leakage check: overlap_check.py.
