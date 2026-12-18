"""Paired relative time reductions. Positive values are faster."""
import random
from statistics import median


def summary(pairs, name, base, seed=7103):
    v = [100 * (1 - row[name] / row[base]) for row in pairs]
    rnd = random.Random(seed)
    dist = sorted(median(rnd.choices(v, k=len(v))) for _ in range(10000))
    return [round(x, 4) for x in (median(v), dist[249], dist[9749])]


def write_matrix(out, mode, target):
    """Small Markdown overview alongside the full, machine-readable data."""
    import csv
    import json

    with (out / "summary.csv").open() as f:
        rows = list(csv.DictReader(f))
    index = {(r["case"], r["input"], r["variant"], r["reference"]): r for r in rows}
    tasks = list(dict.fromkeys(k[:2] for k in index))
    with (out / "summary.md").open("w") as f:
        def line(*items):
            print("| " + " | ".join(map(str, items)) + " |", file=f)

        def cell(case, phase, name, ref, ci=False):
            row = index[case, phase, name, ref]
            effect = float(row["reduction_pct"])
            val = f"{effect:+.2f}%"
            if ci:
                val += f' [{float(row["ci95_low"]):+.2f}, {float(row["ci95_high"]):+.2f}]'
            return val

        if mode == "pilot":
            print("# 预实验 · 相对 b16 的耗时变化\n", file=f)
            print("正值表示用时减少。A/A 是 b16 和自身的对照。各列均为配对中位数，完整区间见 summary.csv。\n", file=f)
            names = ("aa", "off", "b32", "b64", "split", "cdsplit", "orig")
            line("负载", "b16 毫秒", "A/A", *names[1:])
            line("---", *["---:"] * 8)
            for case, phase in tasks:
                ref = index[case, phase, "aa", "b16"]["ref_median_ms"]
                line(case, ref, *(cell(case, phase, k, "b16") for k in names))
            print("\n请同时核对 .text 的变化、热点地址和 A/A 波动。只看最快的一组容易误判。\n", file=f)
        else:
            print(f"# 正式实验 · 新选项相对关闭状态的耗时变化（主线参照 {target}）\n", file=f)
            print("正值表示用时减少。括号内为配对中位数的 95% bootstrap 区间，单位为 %。\n", file=f)
            line("负载", "输入", "关闭时毫秒", "开启时毫秒", "开启对关闭", "开启对主线", "代码段一致")
            line("---", "---", "---:", "---:", "---:", "---:", "---")
            for case, phase in tasks:
                r = index[case, phase, "on", "patched_off"]
                info = json.loads((out / case / "text.json").read_text())
                line(case, phase, r["ref_median_ms"], r["median_ms"],
                     cell(case, phase, "on", "patched_off", True),
                     cell(case, phase, "on", target),
                     "是" if info["on"] == info["patched_off"] else "否")
            print("\n代码段一致只表示新选项开关两侧 .text* 的地址和字节一致。请另外检查命中日志和退化边界。", file=f)
