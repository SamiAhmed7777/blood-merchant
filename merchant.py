"""Single-invoice, synthetic chain consumer. No network or wallet access."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

BRIDGE = Path(__file__).resolve().with_name("bridge")
CHAIN = "SIM:offline"
INVOICE = (CHAIN, "shop-17", 100, 2)
MAX = 2**64 - 1


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def block(parent=None, outputs=(), tag=""):
    data = dict(chain=CHAIN, height=0 if parent is None else parent["height"] + 1,
                parent="0"*64 if parent is None else parent["hash"],
                tag=tag, outputs=list(outputs))
    return dict(data, hash=digest(data))


def output(tx, amount, index=0, address=INVOICE[1]):
    return dict(tx=tx, amount=amount, index=index, address=address)


G = block()
A = block(G, [output("alpha", 60)])
B = block(A, [output("beta", 40)])
C = block(B)
X = block(A, tag="fork")
Y = block(X, [output("beta", 40)])
Z = block(Y)
STEPS = [(G,), (G,A), (G,A,B), (G,A,B,C), (G,A,X), (G,A,X,Y), (G,A,X,Y,Z)]
# Trusted offline source selects the next tip independently of the submitted path.
TIPS = (
    "fcb20b00fc1e27c5d14d057041713aa59c3af45ba6de849b93162497c2b21a68",
    "315ba6763dc80b155c64babf1604a71bc22d7de7366e6a01ce663c3892270ac8",
    "085e1d14f222dde7c3c9df3c2a2b029e6caae728a3493b3ef1f6c91d6e41685a",
    "ade2c5bff794de63955100c2e4cc68715228d186578ecd65449e2e1d3c80c9d4",
    "5386bf7e25a76a211c7fe35a6deb692720371cc026af1393dcca476c19ca02a9",
    "199ecc27691c17a07bfca9898e9749307c544328c09d81be792e5b56f599c5ab",
    "302b4704aad34e5b8bbc4e7b4aa18bd2268b22e729d10869c7e4d91ea840f5bb",
)


def native(*args):
    proc = subprocess.run([BRIDGE, *map(str, args)], text=True, capture_output=True,
                          timeout=10)
    if proc.returncode:
        raise ValueError(proc.stderr.strip() or "Blood rejected observation")
    return proc.stdout.strip()


def header(b):
    return b["height"], b["hash"], b["parent"]


def classify(a, b):
    return native("classify", *header(a), *header(b))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def token(s):
    return type(s) is str and 0 < len(s) <= 64 and s.isascii() and s.isprintable()


def verify(path, anchor, known):
    """Return fresh observations. known is transaction-local history, including orphans."""
    require(1 <= len(path) <= 64 and encode(path[0]) == encode(G), "wrong genesis")
    seen = set()
    rows = []
    for i, b in enumerate(path):
        require(set(b) == set(G) and b["chain"] == CHAIN and type(b["height"]) is int
                and b["height"] == i and type(b["outputs"]) is list
                and type(b["tag"]) is str, "invalid block")
        require(b["hash"] == digest({k:v for k,v in b.items() if k != "hash"}),
                "block contents changed")
        if i:
            require(classify(path[i-1], b) == "append", "missing or unrelated block")
        for item in b["outputs"]:
            require(set(item) == {"tx","index","amount","address"}
                    and token(item["tx"]) and token(item["address"])
                    and type(item["amount"]) is int and 0 < item["amount"] <= MAX
                    and type(item["index"]) is int and 0 <= item["index"] <= MAX,
                    "invalid output")
            key = CHAIN, item["tx"], item["index"]
            value = item["address"], item["amount"]
            require(known.setdefault(key, value) == value, "contradictory output")
            require(key not in seen, "duplicate output")
            seen.add(key)
            rows.append(dict(item, chain=CHAIN, height=i, block=b["hash"], snapshot=anchor))
    require(path[-1]["hash"] == anchor, "untrusted snapshot")
    return rows


def transition(old, path, anchor, known):
    rows = verify(path, anchor, known)
    action = classify(old[-1], path[-1])
    require(action in ("same", "append", "reconcile"), "invalid transition")
    common = 0
    while common < min(len(old), len(path)) and old[common]["hash"] == path[common]["hash"]:
        common += 1
    require(common > 0, "no common ancestor")
    if action == "same":
        require(common == len(old) == len(path), "mismatched replay")
    elif action == "append":
        require(common == len(old) == len(path)-1, "mismatched extension")
    # Replace the entire orphaned suffix. Recompute depths even for surviving outputs.
    active = tuple(old[:common]) + tuple(path[common:])
    args = []
    for r in rows:
        require(r["snapshot"] == active[-1]["hash"] and
                r["block"] == active[r["height"]]["hash"], "stale observation")
        args.extend((r["chain"], r["address"], r["tx"], r["index"], r["amount"], r["height"]))
    received, confirmed, paid = native("evaluate", *INVOICE, len(active)-1, *args).split()
    require(paid in ("true", "false"), "invalid Blood response")
    return dict(tip=anchor, height=len(active)-1, action=action, ancestor=common-1,
                detached=len(old)-common, attached=len(active)-common, observations=rows,
                received=int(received), confirmed=int(confirmed), paid=paid == "true")


def update(db, revision, candidate, interrupt=False):
    """Commit a verified revision. Replay trusted fixtures to reconstruct historical identity."""
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY CHECK(id=1), rev INTEGER, tip TEXT)")
        conn.execute("BEGIN IMMEDIATE")
        saved = conn.execute("SELECT rev,tip FROM state").fetchone()
        prev = -1 if saved is None else saved[0]
        require(saved is None or (type(prev) is int and 0 <= prev < len(TIPS)
                                  and saved[1] == TIPS[prev]), "corrupt checkpoint")
        require(0 <= revision < len(TIPS) and revision in (prev, prev+1), "stale or skipped revision")
        known = {}
        for n in range(prev+1):
            verify(STEPS[n], TIPS[n], known)
        old = STEPS[max(prev, 0)]
        result = transition(old, candidate, TIPS[revision], known)
        conn.execute("INSERT OR REPLACE INTO state VALUES(1,?,?)", (revision, result["tip"]))
        if interrupt:
            os._exit(73)  # Child process only, after SQL write and before commit.
    return result


def crash(db):
    child = subprocess.run([sys.executable, __file__, "--interrupt", str(db), "child"], timeout=20)
    require(child.returncode == 73, "interruption simulation failed")


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp)/"checkpoint.db"
        print("stage          tip           height  received  confirmed  paid  removed  added")
        for i, label in enumerate(["genesis","partial","second credit","settled","fork","re-included","settled again"]):
            if i == 4:
                crash(db)
                prior = update(db, 3, STEPS[3])
                require(prior["paid"] and prior["action"] == "same", "restart mismatch")
                print("Interrupted before commit. Reopened the last committed tip and retried.")
            r = update(db, i, STEPS[i])
            print(f"{label:14} {r['tip'][:12]} {r['height']:7} {r['received']:9} "
                  f"{r['confirmed']:10} {str(r['paid']):5} {r['detached']:7} {r['attached']:6}")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--interrupt" and sys.argv[3] == "child":
        update(sys.argv[2], 4, STEPS[4], interrupt=True)
    else:
        demo()
