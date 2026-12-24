"""Generator 3.1 lightweight profiles: the 3.0 families with corrected payload structure. Deterministic; no new functional messages.

Per family one real platform's style (config/v31/parameters.yaml: payload_style), never an average: counter width and share, checksum,
frame length, round periods. Heartbeats of families whose platform has static messages become static. One rare on-demand message is added per
family because normal traffic must be able to show something new; it is not added to raise the identifier count. H shares 11 messages
(ID and layout) with G, so the two act as related models.
Usage: .venv/bin/python scripts/v31_make_profiles.py   -> dbc/v31_profile_{a..h}.dbc, config/v31/profiles.yaml"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import cantools
import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
Signal, Message = cantools.database.can.Signal, cantools.database.can.Message
PAR = {k: v["value"] for k, v in yaml.safe_load((ROOT / "config/v31/parameters.yaml").read_text()).items()}
WIDTH = {"sum4": 4, "sum8": 8, "crc8": 8}


def used_bits(sig) -> set[int]:
    if sig.byte_order == "little_endian":
        return set(range(sig.start, sig.start + sig.length))
    out, b = set(), sig.start
    for _ in range(sig.length):
        out.add(b)
        b = b - 1 if b % 8 else b + 15
    return out


def build():
    raw = {}
    for f in ("config/profiles/profiles_abc.yaml", "config/fcs2/profiles_d_h.yaml"):
        raw.update(yaml.safe_load((ROOT / f).read_text())["profiles"])
    g_db = None
    out = {}
    for fam in "ABCDEFGH":
        p, st = copy.deepcopy(raw[f"profile_{fam}"]), PAR["payload_style"][fam]
        db = cantools.database.load_file(str(ROOT / p["dbc"]), strict=True)
        order = sorted(p["messages"], key=lambda m: (m["period_ms"], m["name"]))
        cyc = [m["name"] for m in order if m["signals"] and set(m["signals"].values()) != {"counter"}]
        n = len(order)
        hb = [m["name"] for m in order if set(m["signals"].values()) == {"counter"}]
        static = set(hb) if st["counter_bits"] != 2 else set()             # the Honda style has no static message
        with_ctr = set([x for x in cyc if x not in static][: round(st["counter_share"] * n)]) | (set(hb) - static)
        with_sum = set([x for x in cyc if x not in static][: round(st["checksum_share"] * n)]) | (set(hb) - static if st["counter_bits"] == 2 else set())
        short = set([m["name"] for m in reversed(order)][: round((1 - st["dlc8_share"]) * n)])
        msgs, rng = [], np.random.default_rng([3131, ord(fam)])
        for m in p["messages"]:
            old = db.get_message_by_name(m["name"])
            sig = [s for s in old.signals if m["signals"][s.name] != "counter"]
            smap = {s.name: m["signals"][s.name] for s in sig}
            used = set().union(*[used_bits(s) for s in sig]) if sig else set()
            if m["name"] in static:
                sig = [Signal(f"{m['name']}_Config", 0, 32, "little_endian", minimum=0, maximum=2**32 - 1)]
                smap = {sig[0].name: f"const:{int(rng.integers(1, 2**31))}"}
                used = set(range(32))
            cw = st["counter_bits"] if m["name"] in with_ctr else 0
            kw = WIDTH[st["checksum"]] if m["name"] in with_sum else 0
            size = 8 if m["name"] not in short else min(8, max(1, (max(used, default=-1) // 8) + 1 + (1 if cw + kw else 0) + (1 if cw + kw > 8 else 0)))
            free = [b for b in range(size) if not used & set(range(8 * b, 8 * b + 8))]
            need = [x for x in (("sum", kw), ("ctr", cw)) if x[1]]
            one = kw + cw <= 8
            if need and len(free) >= (1 if one else 2):                      # trailer: last byte(s), counter above a 4-bit checksum
                last = free[-1]
                if kw:
                    sig.append(Signal(f"{m['name']}_Checksum", 8 * last, kw, "little_endian", minimum=0, maximum=2**kw - 1))
                    smap[sig[-1].name] = f"checksum:{st['checksum']}"
                if cw:
                    at = 8 * last + (kw if one else 0) if one else 8 * free[-2]
                    sig.append(Signal(f"{m['name']}_Counter", at, cw, "little_endian", minimum=0, maximum=2**cw - 1))
                    smap[sig[-1].name] = "counter"
            msgs.append(Message(old.frame_id, m["name"], size, sig, senders=list(old.senders)))
            m["signals"] = smap
        # the rare on-demand message: one free ID, slow-priority end of the family's range
        taken = {x.frame_id for x in msgs}
        rid = next(i for i in range(max(taken) + 9, 0x7C0) if i not in taken)
        rn = f"{fam}_COMFORT_REQUEST"
        msgs.append(Message(rid, rn, 8, [Signal(f"{rn}_Code", 0, 3, "little_endian", minimum=0, maximum=7)], senders=["BCM"]))
        r = PAR["rare_message"]
        p["messages"].append({"name": rn, "period_ms": 1000, "offset_ms": 0.0, "signals": {f"{rn}_Code": "vocab:8"}, "mode": "sporadic",
                              "rate_per_min": r["rate_per_min"], "burst": r["burst"], "burst_gap_ms": r["gap_ms"]})
        if fam == "H":                                                   # related to G: same ID, layout and style for shared messages
            by = {x.name[2:]: x for x in g_db}
            shared = [x.name[2:] for x in sorted(msgs, key=lambda x: x.frame_id) if x.name[2:] in by and not x.name.endswith("REQUEST")][: PAR["related_pair"]["shared_messages"]]
            gids = {by[k].frame_id for k in by}
            free_ids = iter(i for i in range(0x380, 0x7C0, 3) if i not in gids)
            new = []
            for x in msgs:
                k = x.name[2:]
                new.append(Message(by[k].frame_id if k in shared else next(free_ids), x.name, x.length, x.signals, senders=list(x.senders)))
            msgs = new
        if fam == "G":
            g_db = msgs
        for m in p["messages"]:
            if st["period_map"] and m["period_ms"] in {int(k) for k in st["period_map"]}:
                m["period_ms_style"] = {int(k): v for k, v in st["period_map"].items()}[m["period_ms"]]
        path = ROOT / "dbc" / f"v31_profile_{fam.lower()}.dbc"
        nodes = [cantools.database.can.Node(s) for s in sorted({s for x in msgs for s in x.senders})]
        path.write_text(cantools.database.can.Database(messages=msgs, nodes=nodes).as_dbc_string())
        cantools.database.load_file(str(path), strict=True)
        for k in ("coolant_temp_c", "oil_temp_c"):                       # temperatures are filtered: no flicker between values
            p.get("noise", {}).pop(k, None)
        p["dbc"], p["style_platform"] = f"dbc/{path.name}", st["platform"]
        p["description"] = f"Profile {fam} (generator 3.1 lightweight): {len(p['messages'])} synthetic messages; payload style counts of one calibration platform; SYNTHETIC, not OEM"
        out[f"profile_{fam}"] = p
    (ROOT / "config/v31/profiles.yaml").write_text("# GENERATED by scripts/v31_make_profiles.py. Do not edit by hand.\n" + yaml.safe_dump({"profiles": out}, sort_keys=False, width=150))
    return out


if __name__ == "__main__":
    for k, p in build().items():
        d = cantools.database.load_file(str(ROOT / p["dbc"]))
        q = [list(m["signals"].values()) for m in p["messages"]]
        print(k, len(q), "ids; counter", sum("counter" in x for x in q), "checksum", sum(any(y.startswith("checksum") for y in x) for x in q),
              "static", sum(all(y.startswith("const") for y in x) for x in q), "8 bytes", sum(m.length == 8 for m in d.messages))
