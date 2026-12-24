"""Attack engine (Milestone 2): Flooding, Fuzzy, Malfunction, Replay against single vehicles.

Rules
  * Attacks are created only from configuration (config/attacks_*.yaml); nothing is hard-coded.
  * Every attack frame is a new TxFrame tagged source=attack_injection (extra frame from an
    ATTACKER node) or source=attack_modification (a legitimate ECU frame altered in place; the
    original payload is kept in frame.ref). Benign generation never sees attack information.
  * Times are on the SUMO timeline. An attack generates frames whose generation time lies in
    [start, end). All attack frames pass through the same CAN bus timing model as benign frames.
  * Randomness: one numpy Generator per attack, seeded from (experiment seed, attack_id).
  * Campaign membership: attacks created by src/campaign_scheduler.py carry their campaign_id;
    attacks from an attacks file (isolated, S1) have none. The engine never assigns campaigns.
"""

from __future__ import annotations

import json
import zlib
from collections import deque
from dataclasses import dataclass, field, replace

import numpy as np

from .can_generator import TxFrame, load_dbc
from .v31_model import seal

ATTACKER_NODE = "ATTACKER"
NOT_STARTED = 2 ** 62                  # start/end of an armed, not yet triggered attack (never inside a step)
TRIGGER_QUANTITIES = {"speed_kmh": lambda s: s.speed_mps * 3.6, "accel_mps2": lambda s: s.accel_mps2}
TYPES = ("flooding", "fuzzy", "malfunction", "replay")


class AttackConfigError(ValueError):
    pass


def attack_seed(experiment_seed: int, attack_id: str) -> int:
    return int(np.random.SeedSequence([experiment_seed, zlib.crc32(attack_id.encode())]).generate_state(1)[0])


def _payload(spec, dlc: int, rng) -> bytes:
    if spec in (None, "zeros"):
        return bytes(dlc)
    if spec == "random":
        return bytes(rng.integers(0, 256, dlc, dtype=np.uint8).tolist())
    data = bytes.fromhex(str(spec))
    if len(data) != dlc:
        raise AttackConfigError(f"payload {spec} has {len(data)} bytes, dlc is {dlc}")
    return data


def _period_ns(params: dict, default_ns: int | None = None) -> int:
    if "rate_hz" in params:
        rate = float(params["rate_hz"])
        if rate <= 0:
            raise AttackConfigError("rate_hz must be > 0")
        return max(1, round(1e9 / rate))
    if default_ns is None:
        raise AttackConfigError("rate_hz is required")
    return default_ns


@dataclass
class Attack:
    attack_id: str
    attack_type: str
    vehicle_id: str
    channel: str
    start_ns: int
    end_ns: int
    params: dict
    seed: int
    rng: np.random.Generator = field(repr=False, default=None)
    campaign_id: str | None = None
    generated: int = 0
    skipped_inactive: int = 0
    requested_rate_hz: float | None = None
    arm_ns: int | None = None              # generator 2.0.0: condition-triggered attacks (None = fixed start)
    trigger_ns: int | None = None
    trigger_timeout: bool = False
    duration_ns: int | None = None
    saturated: int = 0                     # generator 2.0.0: malfunction values saturated at the DBC limit

    def _tag(self, sim_time_ns: int, can_id: int, data: bytes, message: str, ref: dict | None = None) -> TxFrame:
        self.generated += 1
        return TxFrame(sim_time_ns, self.vehicle_id, self.channel, can_id, len(data), data, message,
                       source="attack_injection", node=ATTACKER_NODE, attack_id=self.attack_id,
                       attack_type=self.attack_type, campaign_id=self.campaign_id, ref=ref)

    def _grid(self, t0: int, t1: int, period: int, phase_ns: int = 0):
        """Times start + phase + k*period that fall in [t0, t1) and inside the attack window."""
        first = self.start_ns + phase_ns
        lo, hi = max(t0, first), min(t1, self.end_ns)
        if lo >= hi:
            return []
        k = max(0, -(-(lo - first) // period))
        out, t = [], first + k * period
        while t < hi:
            out.append(t)
            t += period
        return out

    # hooks
    def setup(self, ctx: "AttackContext") -> None:
        pass

    def inject(self, t0: int, t1: int, ctx: "AttackContext") -> list[TxFrame]:
        return []

    def modify(self, frame: TxFrame, ctx: "AttackContext") -> TxFrame:
        return frame

    @property
    def params_json(self) -> str:
        return json.dumps(self.params, sort_keys=True, default=str)


class Flooding(Attack):
    def setup(self, ctx):
        p = self.params
        self.can_id = int(p.get("can_id", 0))
        self.dlc = int(p.get("dlc", 8))
        if not (0 <= self.can_id <= 0x7FF and 0 <= self.dlc <= 8):
            raise AttackConfigError(f"{self.attack_id}: invalid can_id/dlc")
        self.period = _period_ns(p)
        self.requested_rate_hz = float(p["rate_hz"])
        self.payload_spec = p.get("payload", "zeros")
        self.fixed = None if self.payload_spec == "random" else _payload(self.payload_spec, self.dlc, None)

    def inject(self, t0, t1, ctx):
        return [self._tag(t, self.can_id, self.fixed if self.fixed is not None else _payload("random", self.dlc, self.rng),
                          "FLOOD", {"payload_mode": self.payload_spec})
                for t in self._grid(t0, t1, self.period)]


class Fuzzy(Attack):
    def setup(self, ctx):
        p = self.params
        self.mode = p.get("mode")
        if self.mode not in ("id", "payload", "both"):
            raise AttackConfigError(f"{self.attack_id}: fuzzy mode must be id | payload | both")
        self.period = _period_ns(p)
        self.requested_rate_hz = float(p["rate_hz"])
        lo, hi = p.get("id_range", [0, 0x7FF])
        self.id_lo, self.id_hi = int(lo), int(hi)
        if not (0 <= self.id_lo <= self.id_hi <= 0x7FF):
            raise AttackConfigError(f"{self.attack_id}: bad id_range")
        self.dlc_spec = p.get("dlc", 8)
        if self.mode == "payload":
            self.can_id = int(p["can_id"])          # fixed ID required
        if self.mode == "id":
            self.fixed_dlc = 8 if self.dlc_spec == "random" else int(self.dlc_spec)
            self.fixed_payload = _payload(p.get("payload", "zeros"), self.fixed_dlc, None)

    def inject(self, t0, t1, ctx):
        out = []
        for t in self._grid(t0, t1, self.period):
            if self.mode == "id":
                cid, data = int(self.rng.integers(self.id_lo, self.id_hi + 1)), self.fixed_payload
            else:
                cid = self.can_id if self.mode == "payload" else int(self.rng.integers(self.id_lo, self.id_hi + 1))
                dlc = int(self.rng.integers(0, 9)) if self.dlc_spec == "random" else int(self.dlc_spec)
                data = _payload("random", dlc, self.rng)
            out.append(self._tag(t, cid, data, "FUZZ", {"fuzzy_mode": self.mode}))
        return out


class Malfunction(Attack):
    """A frame of a real DBC message carrying a wrong value of one signal.
    mode=inject : attacker node sends extra frames of that message (other signals and the
                  counter follow the latest legitimate frame, so only the target signal is wrong).
    mode=replace: the legitimate ECU frames inside the window carry the wrong value (compromised ECU)."""

    def setup(self, ctx):
        p = self.params
        self.mode = p.get("mode", "inject")
        if self.mode not in ("inject", "replace"):
            raise AttackConfigError(f"{self.attack_id}: malfunction mode must be inject | replace")
        prof = ctx.profiles[self.vehicle_id]
        db = load_dbc(prof.dbc)
        try:
            self.msg = db.get_message_by_name(p["message"])
            self.sig = self.msg.get_signal_by_name(p["signal"])
        except KeyError as e:
            raise AttackConfigError(f"{self.attack_id}: {e} not in DBC") from e
        spec_msg = next(m for m in prof.messages if m.name == self.msg.name)
        self.counter_sig = next((s for s, q in spec_msg.signals.items() if q == "counter"), None)
        self.counter_mod = 2 ** self.msg.get_signal_by_name(self.counter_sig).length if self.counter_sig else 16
        self.spec_msg, self.stale = spec_msg, bool(p.get("stale_checksum", False)) and self.mode == "inject"
        if self.sig.name == self.counter_sig:
            raise AttackConfigError("manipulating the counter is not a semantic malfunction")
        self.manip = dict(p["manipulation"])
        if self.manip.get("strategy") not in ("constant", "offset", "scale", "ramp"):
            raise AttackConfigError(f"{self.attack_id}: manipulation strategy constant|offset|scale|ramp")
        spec = next(m for m in prof.messages if m.name == self.msg.name)
        self.period = _period_ns(p, round(spec.period_ms * 1e6))
        self.requested_rate_hz = 1e9 / self.period
        self.phase_ns = round(float(p.get("phase_ms", 0.0)) * 1e6)

    def malicious_value(self, t: int, expected: float) -> float:
        m, s = self.manip, self.manip["strategy"]
        if s == "constant":
            v = float(m["value"])
        elif s == "offset":
            v = expected + float(m["offset"])
        elif s == "scale":
            v = expected * float(m["factor"])
        else:
            frac = (t - self.start_ns) / max(1, self.end_ns - self.start_ns)
            v = float(m["from"]) + (float(m["to"]) - float(m["from"])) * frac
        lo, hi = self.sig.minimum, self.sig.maximum
        if (lo is not None and v < lo - 1e-9) or (hi is not None and v > hi + 1e-9):
            if s not in ("offset", "scale"):
                # Never clamp silently: a fixed (constant / ramp) value outside the range is a configuration error.
                raise AttackConfigError(f"{self.attack_id}: value {v} outside DBC range [{lo}, {hi}] of {self.sig.name}")
            # generator 2.0.0: a state-dependent forged value (offset / scale of a large live value) beyond the range
            # saturates at the encodable limit, as an ECU encoder would. Never silent: counted per attack
            # (saturated_values in metadata attacks_runtime). Generator <= 1.3.0 raised instead; no run that
            # completed under 1.3.0 contains such a value, so earlier outputs are unchanged.
            v = min(max(v, lo if lo is not None else v), hi if hi is not None else v)
            self.saturated += 1
        return v

    def _forge(self, base_data: bytes, t: int, counter: int | None):
        values = self.msg.decode(base_data, decode_choices=False)
        expected = float(values[self.sig.name])
        bad = self.malicious_value(t, expected)
        values[self.sig.name] = bad
        if counter is not None and self.counter_sig:
            values[self.counter_sig] = counter
        data = bytes(self.msg.encode(values, scaling=True, padding=False, strict=True))
        if not self.stale:                                 # generator 3.1; no effect on messages without a checksum
            data = seal(self.spec_msg, self.msg, data)
        actual = float(self.msg.decode(data, decode_choices=False)[self.sig.name])   # after DBC quantisation
        return data, expected, actual

    def inject(self, t0, t1, ctx):
        if self.mode != "inject":
            return []
        out = []
        for t in self._grid(t0, t1, self.period, self.phase_ns):
            last = ctx.last_benign(self.vehicle_id, self.msg.frame_id, t)
            if last is None:
                continue                                   # nothing legitimate observed yet
            ctr = None
            if self.counter_sig:                         # this profile's rolling counter, if the message has one
                ctr = (int(self.msg.decode(last.data, decode_choices=False)[self.counter_sig]) + 1) % self.counter_mod
            data, expected, actual = self._forge(last.data, t, ctr)
            out.append(self._tag(t, self.msg.frame_id, data, self.msg.name, {
                "message": self.msg.name, "signal": self.sig.name, "expected_value": expected,
                "malicious_value": actual, "reference_payload": last.data.hex().upper(),
                "reference_sim_time_ns": last.sim_time_ns}))
        return out

    def modify(self, frame, ctx):
        if (self.mode != "replace" or frame.vehicle_id != self.vehicle_id or frame.can_id != self.msg.frame_id
                or frame.source != "benign_generator" or not (self.start_ns <= frame.sim_time_ns < self.end_ns)):
            return frame
        data, expected, actual = self._forge(frame.data, frame.sim_time_ns, None)
        self.generated += 1
        return replace(frame, data=data, source="attack_modification", attack_id=self.attack_id,
                       attack_type=self.attack_type, campaign_id=self.campaign_id, ref={
                           "message": self.msg.name, "signal": self.sig.name, "expected_value": expected,
                           "malicious_value": actual, "original_payload": frame.data.hex().upper()})


class Replay(Attack):
    def setup(self, ctx):
        p = self.params
        self.source_vehicle = p.get("source_vehicle", self.vehicle_id)
        if "window_ns" in p:                         # exact window from the campaign scheduler
            self.w0, self.w1 = int(p["window_ns"][0]), int(p["window_ns"][1])
        else:
            w0, w1 = p["window_s"]
            self.w0, self.w1 = round(float(w0) * 1e9), round(float(w1) * 1e9)
        self.offset_ns = round(float(p.get("time_offset_ms", 0.0)) * 1e6)
        ids = p.get("can_ids", "all")
        self.ids = None if ids == "all" else {int(i) for i in ids}
        if not (0 <= self.w0 < self.w1 <= self.start_ns) or self.start_ns - self.w0 < 100_000_000:
            raise AttackConfigError(f"{self.attack_id}: need 0 <= window start < window end <= replay start "
                                    f"and window start >= 100 ms before replay start")
        # Replayed frames are generated at start + (tx_end - w0) + offset with w0 <= tx_end < w1.
        self.end_ns = self.start_ns + (self.w1 - self.w0) + self.offset_ns
        # Source history (generator 1.3.0): the context offers every transmission of the source bus, in bus
        # order; only those this attack can select are kept (same predicate as before), so memory is bounded
        # by the source window instead of the whole session.
        self._queue: deque = deque()
        self._ctx = ctx
        ctx.watch_replay(self)

    def offer(self, tx) -> None:
        if (self.w0 <= tx.end_ns < self.w1 and tx.frame.source == "benign_generator"
                and (self.ids is None or tx.frame.can_id in self.ids)):
            self._queue.append((self.start_ns + (tx.end_ns - self.w0) + self.offset_ns, tx))
            refs = self._ctx.replay_source_refs           # the recorder keeps this frame's UID until replayed
            refs[id(tx.frame)] = refs.get(id(tx.frame), 0) + 1

    def inject(self, t0, t1, ctx):
        if t1 <= self.start_ns or t0 >= self.end_ns:
            return []
        # A frame needed for replay time < t1 ended before w0 + (t1 - start) <= t0 (start - w0 >= 100 ms >
        # one step), so its bus decision is already final when it is needed.
        out = []
        while self._queue and self._queue[0][0] < t1:
            t, tx = self._queue.popleft()
            if t < t0:
                raise AttackConfigError(f"{self.attack_id}: replay frame at {t} ns observed too late")
            o = tx.frame
            out.append(self._tag(t, o.can_id, o.data, o.message, {
                "original_frame": o, "original_sim_time_ns": o.sim_time_ns, "original_tx_end_ns": tx.end_ns,
                "source_vehicle": self.source_vehicle, "target_vehicle": self.vehicle_id,
                "original_payload": o.data.hex().upper()}))
        return out


class BenignEvent(Attack):
    """fleetcan-sim-3.0: legitimate (non-attack) traffic added to one vehicle bus, used for synchronised fleet events
    and single-vehicle benign anomalies (dataset3_design_proposal.md §3.2, §4.5).
    kind=uds_session : diagnostic / OTA request-response pairs (request_id, response_id) at rate_hz
    kind=mode_status : a fleet mode-status message (can_id) at rate_hz carrying mode and a rolling counter
    kind=event_burst : extra copies of the latest legitimate frame of one DBC message at rate_hz (bus-load spike)
    Frames carry source=benign_event and no attack_id (ground truth: benign); the event id is kept in TxFrame.message
    as "EVT:<event_id>", which only the ground-truth tables see."""

    def setup(self, ctx):
        p = self.params
        self.kind = p.get("kind")
        if self.kind not in ("uds_session", "mode_status", "event_burst"):
            raise AttackConfigError(f"{self.attack_id}: benign_event kind must be uds_session | mode_status | event_burst")
        self.period = _period_ns(p)
        self.requested_rate_hz = float(p["rate_hz"])
        self.node = str(p.get("node", "TELEMATICS"))
        if self.kind == "uds_session":
            self.req_id, self.resp_id = int(p.get("request_id", 0x7DF)), int(p.get("response_id", 0x7E8))
            self.resp_delay_ns = round(float(p.get("response_delay_ms", 5.0)) * 1e6)
            self.pids = [int(x) for x in p.get("pids", [0x0C, 0x0D, 0x05, 0x11])]
            if not (0 < self.resp_delay_ns < self.period):
                raise AttackConfigError(f"{self.attack_id}: response_delay_ms must be inside one request period")
        elif self.kind == "mode_status":
            self.can_id, self.mode = int(p["can_id"]), int(p.get("mode", 1)) & 0xFF
        else:
            db = load_dbc(ctx.profiles[self.vehicle_id].dbc)
            self.can_id = db.get_message_by_name(p["message"]).frame_id
        for cid in (getattr(self, "req_id", None), getattr(self, "resp_id", None), getattr(self, "can_id", None)):
            if cid is not None and not 0 <= cid <= 0x7FF:
                raise AttackConfigError(f"{self.attack_id}: invalid can_id")

    def _ev(self, t, can_id, data, ref):
        self.generated += 1
        return TxFrame(t, self.vehicle_id, self.channel, can_id, len(data), data, f"EVT:{self.attack_id}",
                       source="benign_event", node=self.node, ref=dict(ref, kind=self.kind))

    def inject(self, t0, t1, ctx):
        out = []
        if self.kind == "uds_session":
            for t in self._grid(t0, t1, self.period):
                k = (t - self.start_ns) // self.period
                pid = self.pids[k % len(self.pids)]
                out.append(self._ev(t, self.req_id, bytes([0x02, 0x01, pid, 0, 0, 0, 0, 0]), {"role": "request"}))
            for t in self._grid(t0, t1, self.period, self.resp_delay_ns):
                k = (t - self.start_ns - self.resp_delay_ns) // self.period
                pid = self.pids[k % len(self.pids)]
                val = self.rng.integers(0, 256, 2, dtype=np.uint8).tolist()
                out.append(self._ev(t, self.resp_id, bytes([0x04, 0x41, pid, *val, 0, 0, 0]), {"role": "response"}))
        elif self.kind == "mode_status":
            for t in self._grid(t0, t1, self.period):
                k = (t - self.start_ns) // self.period
                out.append(self._ev(t, self.can_id, bytes([self.mode, k % 16, 0, 0, 0, 0, 0, 0]), {"mode": self.mode}))
        else:
            for t in self._grid(t0, t1, self.period):
                last = ctx.last_benign(self.vehicle_id, self.can_id, t)
                if last is not None:
                    out.append(self._ev(t, self.can_id, last.data, {"copy_of_sim_time_ns": last.sim_time_ns}))
        return out


CLASSES = {"flooding": Flooding, "fuzzy": Fuzzy, "malfunction": Malfunction, "replay": Replay,
           "benign_event": BenignEvent}


class AttackContext:
    """Read-only view of the bus for attackers: what was generated/transmitted so far."""

    def __init__(self, profiles: dict):
        self.profiles = profiles               # vehicle_id -> VehicleProfile
        self._replay_watch: dict[str, list] = {}   # source vehicle -> Replay attacks reading its bus
        self.replay_source_refs: dict[int, int] = {}  # id(source frame) -> pending replays (recorder UID lookup)
        self._last: dict[tuple, list] = {}

    def record_generated(self, frames):
        for f in frames:
            if f.source == "benign_generator":
                hist = self._last.setdefault((f.vehicle_id, f.can_id), [])
                hist.append(f)
                if len(hist) > 8:
                    del hist[:-4]

    def watch_replay(self, attack) -> None:
        self._replay_watch.setdefault(attack.source_vehicle, []).append(attack)

    def record_transmitted(self, txs):
        """Offer each transmission (in bus order) to the Replay attacks that read its bus; nothing else is kept."""
        if not self._replay_watch:
            return
        for tx in txs:
            for a in self._replay_watch.get(tx.frame.vehicle_id, ()):
                a.offer(tx)

    def last_benign(self, vehicle_id, can_id, t):
        hist = self._last.get((vehicle_id, can_id), [])
        for f in reversed(hist[-4:]):
            if f.sim_time_ns <= t:
                return f
        return None


class AttackEngine:
    def __init__(self, attack_cfgs: list[dict], fleet, profiles_by_vehicle: dict, experiment_seed: int,
                 campaign_ids: set[str] | None = None):
        self.ctx = AttackContext(profiles_by_vehicle)
        self.transmitted: dict[str, int] = {}
        chan = {a.vehicle_id: a.channel for a in fleet}
        self.attacks: list[Attack] = []
        self.events: list[BenignEvent] = []          # fleetcan-sim-3.0: benign events (never attacks)
        seen = set()
        for c in attack_cfgs:
            aid, typ, vid = c.get("attack_id"), c.get("type"), c.get("vehicle")
            if not aid or aid in seen:
                raise AttackConfigError(f"missing or duplicate attack_id {aid}")
            if typ == "benign_event":
                if vid not in chan or c.get("campaign_id"):
                    raise AttackConfigError(f"{aid}: benign_event needs a known vehicle and no campaign_id")
                seen.add(aid)
                start = int(c["start_ns"]) if "start_ns" in c else round(float(c["start_s"]) * 1e9)
                end = start + (int(c["duration_ns"]) if "duration_ns" in c else round(float(c["duration_s"]) * 1e9))
                seed = attack_seed(experiment_seed, aid)
                ev = BenignEvent(aid, typ, vid, chan[vid], start, end, dict(c.get("params") or {}), seed,
                                 np.random.default_rng(seed))
                ev.setup(self.ctx)
                if ev.end_ns <= ev.start_ns:
                    raise AttackConfigError(f"{aid}: duration must be > 0")
                self.events.append(ev)
                continue
            if typ not in TYPES:
                raise AttackConfigError(f"{aid}: unknown type {typ}")
            if vid not in chan:
                raise AttackConfigError(f"{aid}: unknown vehicle {vid}")
            cid = c.get("campaign_id") or None
            if cid is not None and cid not in (campaign_ids or set()):
                raise AttackConfigError(f"{aid}: campaign {cid} is not defined by the campaign scheduler")
            seen.add(aid)
            start = int(c["start_ns"]) if "start_ns" in c else round(float(c["start_s"]) * 1e9)
            end = start + (int(c["duration_ns"]) if "duration_ns" in c else round(float(c.get("duration_s", 0)) * 1e9))
            params = dict(c.get("params") or {})
            # generator 2.0.0: rng_scope=campaign gives every member of a campaign the same random stream
            # generator 3.2.0: rng_group names attacks that run the same tool with the same random stream (campaign or not)
            seed = attack_seed(experiment_seed, str(params["rng_group"]) if params.get("rng_group") else
                               cid if params.get("rng_scope") == "campaign" and cid else aid)
            a = CLASSES[typ](aid, typ, vid, chan[vid], start, end, params, seed,
                             np.random.default_rng(seed), campaign_id=cid)
            a.setup(self.ctx)
            if a.end_ns <= a.start_ns:
                raise AttackConfigError(f"{aid}: duration must be > 0")
            trig = params.get("trigger")
            if trig:
                if typ == "replay":
                    raise AttackConfigError(f"{aid}: condition triggers are not supported for replay")
                if trig.get("quantity") not in TRIGGER_QUANTITIES or trig.get("op") not in (">=", "<="):
                    raise AttackConfigError(f"{aid}: trigger needs quantity in {sorted(TRIGGER_QUANTITIES)} and op >= | <=")
                a.arm_ns, a.duration_ns = a.start_ns, a.end_ns - a.start_ns
                a.start_ns = a.end_ns = NOT_STARTED
            self.attacks.append(a)

    def _resolve_triggers(self, t0: int, states: dict) -> None:
        """Start armed condition-triggered attacks at the first SUMO step (>= arm time) at which the target
        vehicle's own state satisfies the condition, or at arm + timeout_s if it never does."""
        for a in self.attacks:
            if a.arm_ns is None or a.trigger_ns is not None or t0 < a.arm_ns:
                continue
            trig = a.params["trigger"]
            st = states.get(a.vehicle_id)
            met = False
            if st is not None:
                x = TRIGGER_QUANTITIES[trig["quantity"]](st)
                met = x >= float(trig["value"]) if trig["op"] == ">=" else x <= float(trig["value"])
            timeout = t0 >= a.arm_ns + round(float(trig.get("timeout_s", 30.0)) * 1e9)
            if met or timeout:
                a.trigger_ns, a.trigger_timeout = t0, bool(timeout and not met)
                a.start_ns, a.end_ns = t0, t0 + a.duration_ns

    def process(self, frames: list[TxFrame], t0: int, t1: int, active: set[str], states: dict | None = None) -> list[TxFrame]:
        if states is not None:
            self._resolve_triggers(t0, states)
        self.ctx.record_generated(frames)
        if not self.attacks and not self.events:
            return frames
        out = []
        for f in frames:
            for a in self.attacks:
                f = a.modify(f, self.ctx)
            out.append(f)
        for a in self.attacks + self.events:
            injected = a.inject(t0, t1, self.ctx)
            if a.vehicle_id not in active:
                a.skipped_inactive += len(injected)
                a.generated -= len(injected)
                continue
            out.extend(injected)
        out.sort(key=lambda fr: (fr.sim_time_ns, fr.vehicle_id, fr.can_id))
        return out

    def observe(self, txs) -> None:
        self.ctx.record_transmitted(txs)
        for tx in txs:
            if tx.frame.attack_id:
                self.transmitted[tx.frame.attack_id] = self.transmitted.get(tx.frame.attack_id, 0) + 1

    def describe(self) -> list[dict]:
        return [{"attack_id": a.attack_id, "attack_type": a.attack_type, "vehicle_id": a.vehicle_id,
                 "campaign_id": a.campaign_id, "arm_ns": a.arm_ns, "trigger_ns": a.trigger_ns,
                 "trigger_timeout": a.trigger_timeout, "saturated_values": a.saturated,
                 "channel": a.channel, "start_ns": a.start_ns, "end_ns": a.end_ns, "seed": a.seed,
                 "requested_rate_hz": a.requested_rate_hz, "generated": a.generated,
                 "skipped_inactive": a.skipped_inactive, "params": a.params_json}
                for a in self.attacks]

    def describe_events(self) -> list[dict]:
        return [{"event_id": e.attack_id, "kind": e.kind, "vehicle_id": e.vehicle_id, "channel": e.channel,
                 "start_ns": e.start_ns, "end_ns": e.end_ns, "seed": e.seed, "requested_rate_hz": e.requested_rate_hz,
                 "generated": e.generated, "skipped_inactive": e.skipped_inactive, "params": e.params_json}
                for e in self.events]


def resolve_semantic_targets(attack_cfgs: list[dict], profiles_by_vehicle: dict) -> list[dict]:
    """Resolve profile-independent targets to each vehicle's own CAN encoding.

    params.target: <role> (vehicle_speed, engine_rpm, accelerator, brake, steering)
      malfunction -> params.message / params.signal of that vehicle's profile
      fuzzy (mode payload) -> params.can_id of the role's message in that profile
    Campaign members therefore share the semantic target, not the bytes or CAN ID.
    """
    import copy
    out = []
    for c in attack_cfgs:
        c = copy.deepcopy(c)
        p = c.setdefault("params", {})
        role = p.get("target")
        if role:
            prof = profiles_by_vehicle[c["vehicle"]]
            if role not in prof.roles:
                raise AttackConfigError(f"{c['attack_id']}: profile {prof.name} has no role {role}")
            msg, sig = prof.roles[role]
            if c["type"] == "malfunction":
                p["message"], p["signal"] = msg, sig
            elif c["type"] == "fuzzy" and p.get("mode") == "payload":
                p["can_id"] = load_dbc(prof.dbc).get_message_by_name(msg).frame_id
            else:
                raise AttackConfigError(f"{c['attack_id']}: params.target applies to malfunction or fuzzy payload mode")
            p["resolved_for_profile"] = prof.name
        out.append(c)
    return out


def build_attacks(attack_configs, fleet=None, profiles_by_vehicle=None, seed=0, campaign_ids=None) -> AttackEngine:
    return AttackEngine(attack_configs or [], fleet or [], profiles_by_vehicle or {}, seed, campaign_ids)
