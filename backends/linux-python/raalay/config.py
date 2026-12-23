# config.py — satu-satunya pintu ke shared/constants.json (aturan #5)
import json
import os

# Naik maksimal 4 level dari package ini nyari shared/constants.json
# (repo layout: backends/linux-python/raalay/config.py -> root/shared/)
_HERE = os.path.dirname(os.path.abspath(__file__))


def _find_constants_file():
    env = os.environ.get("RAALAY_CONSTANTS")
    if env and os.path.isfile(env):
        return env
    cur = _HERE
    for _ in range(4):
        cur = os.path.dirname(cur)
        cand = os.path.join(cur, "shared", "constants.json")
        if os.path.isfile(cand):
            return cand
    return None


_path = _find_constants_file()
if _path is None:
    raise RuntimeError(
        "shared/constants.json nggak ketemu dari %s; "
        "set env RAALAY_CONSTANTS kalau repo dipindah." % _HERE
    )

with open(_path, "r", encoding="utf-8") as _f:
    CONSTANTS = json.load(_f)


def constants() -> dict:
    return dict(CONSTANTS)
