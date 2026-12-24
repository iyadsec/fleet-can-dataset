"""Version identifiers stored in every session's metadata (prevents silently mixing incompatible runs).

SCHEMA_VERSION      raw + ground-truth table layout and semantics (src/recorder.py, src/ground_truth.py)
GENERATOR_VERSION   generator behaviour (SUMO coupling, CAN model, bus model, attacks, campaigns)
DESCRIPTOR_VERSION  analysis layer (24-value descriptor, windowing, timestamps)
Bump the relevant version whenever a change could alter generated or derived data.
"""

SCHEMA_VERSION = "1.0"
GENERATOR_VERSION = "3.0.0"   # 1.1.0: N<k profile subset, optional ECU release jitter
                              # 1.2.0: optional generated SUMO routes for arbitrary N (M8); legacy path unchanged
                              # 1.3.0: bounded-memory streaming recorder / validator / analysis (M8.1); semantics unchanged
                              # 2.0.0: M12 profiles D-H, event messages, sensor noise, campaign controller, condition
                              #        triggers, shared rng scope, malfunction value saturation (fleetcan-sim-2.0)
                              # 2.0.1: in-process loopback CAN transport (data unchanged, verified bit-identical);
                              #        fcs2 design: one delivery-latency draw for S2 independent attacks (fleetcan-sim-2.0.1)
                              # 3.0.0: benign_event traffic (diagnostic sessions, mode status, event bursts) and the
                              #        grid_rings_v3 route method (several networks); 2.0.1 behaviour unchanged (fleetcan-sim-3.0)
GENERATOR_VERSION_31 = "3.1.0-dev"  # configurations with simulation.mobility; without it the 3.0.0 behaviour is unchanged
DESCRIPTOR_VERSION = "1.0"
GENERATOR_VERSION_32 = "3.5.0-dev"  # configurations whose driver model has a warm-up (network_walk_v1). 3.2.0-dev = commit 181a1a9. 3.3.1-dev: start in the matching gear, no double polls. 3.4.0-dev (Amendment 10): slowdowns on town roads only, smoother filler, equal run times outside campaigns, neutral twin names. 3.5.0-dev (Amendment 11): four kinds of flooding identifier
