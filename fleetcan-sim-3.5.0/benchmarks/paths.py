"""Folders used by the benchmark scripts, set by environment variables (see README.md)."""
import os
_f = lambda name, default: os.path.join(os.path.abspath(os.path.expanduser(os.environ.get(name, default))), "")
HERE = _f("", os.path.dirname(os.path.abspath(__file__)))
PACKAGES = _f("FLEETCAN_PACKAGES", "packages")      # holds the unpacked editions standard/, hard_attack/, full/
WORK = _f("FLEETCAN_WORK", "work")                  # intermediate files, about 20 GB
RESULTS = _f("FLEETCAN_RESULTS", "results")         # result tables
REAL = _f("FLEETCAN_REAL", "real")                  # holds can-train-and-test/ and "In-Vehicle Network Intrusion Detection Challenge/" (transfer test only)
REFERENCE = _f("FLEETCAN_REFERENCE", "reference")   # holds road/road.zip, can_mirgu_eval/raw/, comma_car_segments/ (transfer test only)
TOOLS = PACKAGES + "standard/tools"
