"""Load a FleetCAN-Sim package. Needs pandas and pyarrow only.

    from fleetcan import FleetCAN
    ds = FleetCAN("path/to/package")
    ds.sessions("trainB")                    # session names of a split
    f = ds.frames(session)                   # what a detector may see
    y = ds.labels(session)                   # ground truth, same rows in the same order
    ds.truth("attacks")                      # ground-truth tables: sessions, vehicles, attacks, campaigns, lookalike_sets, benign_events
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

BENIGN_TRACK, ATTACK_TRACK = ("trainB", "validationB"), ("trainA", "validationA")
TESTS = ("T1", "T2", "T3", "T4", "T5")


class FleetCAN:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.splits = pd.read_csv(self.root / "splits.csv")
        self._split = self.splits.set_index("session").split

    def sessions(self, split: str | None = None, fleet_type: str | None = None) -> list[str]:
        s = self.splits
        if split:
            s = s[s.split == split]
        if fleet_type:
            s = s[s.fleet_type == fleet_type]
        return s.session.tolist()

    def _read(self, kind: str, session: str, vehicle: str | None, columns) -> pd.DataFrame:
        f = self.root / kind / self._split[session] / f"{session}.parquet"
        t = pq.read_table(f, columns=columns, filters=[("vehicle", "==", vehicle)] if vehicle else None)
        return t.to_pandas(strings_to_categorical=True)

    def frames(self, session: str, vehicle: str | None = None, columns=None) -> pd.DataFrame:
        """Frames in bus order, vehicle after vehicle. Times are those of each vehicle's own clock."""
        return self._read("frames", session, vehicle, columns)

    def labels(self, session: str, vehicle: str | None = None, columns=None) -> pd.DataFrame:
        return self._read("labels", session, vehicle, columns)

    def vehicles(self, session: str) -> list[str]:
        p = self.profiles()
        return p[p.session == session].vehicle.tolist()

    def profiles(self) -> pd.DataFrame:
        """Vehicle models. A fleet operator knows these, so a detector may use them."""
        return pd.read_csv(self.root / "operator_metadata/vehicle_profiles.csv")

    def truth(self, table: str) -> pd.DataFrame:
        return pd.read_csv(self.root / "ground_truth" / f"{table}.csv", keep_default_na=True, dtype={"member_pattern": "object", "pattern": "object", "pair": "object", "pair_role": "object"})
