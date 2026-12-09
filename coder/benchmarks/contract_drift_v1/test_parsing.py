import json
from pathlib import Path
from parsing import parse_files

A = "export const a = 1;\n"

def blk(info, body=A): return f"```{info}\n{body}```\n"

def test_header_inside_fence():
    assert parse_files(blk("ts", "// FILE: src/a.ts\n" + A)) == {"src/a.ts": A}

def test_header_before_fence_slashes():          # the observed gemma failure
    assert parse_files("// FILE: src/a.ts\n" + blk("ts")) == {"src/a.ts": A}

def test_markdown_header_bold_backtick_and_file_label():
    for hdr in ["### src/a.ts", "**src/a.ts**", "`src/a.ts`", "File: src/a.ts", "**File:** `src/a.ts`", "#### `./src/a.ts`"]:
        assert parse_files(f"Intro text\n\n{hdr}\n\n" + blk("tsx")) == {"src/a.ts": A}, hdr

def test_info_string_paths():
    for info in ["tsx // src/a.ts", "ts:src/a.ts", 'ts title="src/a.ts"']:
        assert parse_files(blk(info)) == {"src/a.ts": A}, info

def test_multiple_files_mixed_styles_and_prose():
    t = "Fix:\n// FILE: src/a.ts\n" + blk("ts") + "\nthen\n" + blk("ts", "// FILE: src/b.tsx\nexport const b = 2;\n")
    assert parse_files(t) == {"src/a.ts": A, "src/b.tsx": "export const b = 2;\n"}

def test_unnamed_block_ignored_and_prose_line_not_a_path():
    assert parse_files("Run this:\n" + blk("bash", "npm test\n")) == {}
    assert parse_files("Edit the file src/a.ts as follows:\n" + blk("ts")) == {}

def test_last_duplicate_wins():
    assert parse_files(blk("ts", "// FILE: src/a.ts\n1\n") + blk("ts", "// FILE: src/a.ts\n2\n"))["src/a.ts"] == "2\n"

def test_all_logged_parse_fails_now_parse():
    for f in ("baseline_v2.jsonl", "diag_k2.jsonl"):
        p = Path(__file__).parent / "results" / f
        if p.exists():
            for l in p.read_text().splitlines():
                r = json.loads(l)
                if "raw_completion" in r:
                    assert parse_files(r["raw_completion"]), (r["task"], r["sample"])
