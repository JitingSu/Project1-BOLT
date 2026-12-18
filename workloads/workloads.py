"""Return argv for a single-process workload. Inputs are deterministic."""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APPS = {"tight": "loops", "multi": "loops", "short": "loops",
        "lua": "lua", "sql": "sqlite", "sort": "sort"}
SEED = {"train": 41, "dev": 73, "test": 137, "shift": 233, "tiny": 17}


def workload(case, phase, directory, scale=1.0):
    seed = SEED[phase]
    if phase == "tiny":
        scale = 0.0001
    if case in ("tight", "multi", "short"):
        trip = {"tight": 256, "multi": 256, "short": 4}[case]
        mask = (3 if phase == "shift" else 15) if case == "multi" else 0
        if phase == "test" and trip > 4:
            trip = 320
        reps = max(1, int(650_000_000 * scale / trip))
        return list(map(str, (seed, trip, mask, reps)))
    if case == "lua":
        return [str(ROOT / "task.lua"), str(seed), str(max(1, int(42_000_000 * scale))),
                "table" if phase == "shift" else "mix"]
    if case == "sql":
        n = 37 if phase == "tiny" else 100000 + seed * 10
        script = f"""PRAGMA temp_store=MEMORY;
CREATE TABLE t(k INTEGER PRIMARY KEY, a INTEGER, b INTEGER);
WITH RECURSIVE r(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM r WHERE x<{n})
INSERT INTO t SELECT x, ((x*48271+{seed})%65537), ((x*181+{seed})%1501) FROM r;
"""
        if phase == "shift":
            query = "SELECT b%8, sum(a), count(*) FROM t GROUP BY b%8 ORDER BY 1;"
            count = 36
        else:
            query = "SELECT sum((a*7+b)%103), count(*) FROM t WHERE (a & 15)<11;"
            count = 135
        sql = directory / f"{phase}.sql"
        sql.write_text(script + (query + "\n") * max(1, int(count * scale)))
        return ["-batch", "-bail", "-init", "/dev/null", ":memory:",
                '.read "' + str(sql) + '"']
    if case == "sort":
        # Use an input file to keep the random data generator out of the program.
        size = min(50_000_000, max(4, int(5_000_000 * scale)))
        path = directory / f"{phase}.u32"
        path.write_bytes(hashlib.shake_256(str(seed).encode()).digest(size * 4))
        return [str(path), str(size)]
    raise ValueError(case)
