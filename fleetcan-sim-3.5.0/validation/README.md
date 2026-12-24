# Validation evidence

The method, its changes and its deviations are described in `../docs/06_VALIDATION_PROTOCOL.md`, the results in `../docs/07_VALIDATION_RESULTS.md`.

**What is here.** `scripts/` holds the scripts of the final validation as they were run, with private folder names shortened and the wording of the lock on the final sets changed. `evidence/` holds their printed outputs with shortened folder names. The scripts expect the authors' folder layout and real recordings that we do not redistribute. They document the method and cannot be started from this folder.

| Evidence | Content |
|---|---|
| `final_A.txt`, `final_B.txt`, `final_A_structure.csv` | Final sets A and B: driving, statistics, structure |
| `autohack_test_file.txt`, `autohack_training_file.txt` | Timing and load against AutoHack |
| `opening_log.txt` | When each final set was opened |
| `limits_real_to_real_spread.txt` | Spread between real car models, the basis of the limits |
| `model_selection_physical_check.csv` | Check of all fitted settings of both driver models |
| `development_3.txt` | Last development set |
| `planted_faults.txt` | Whether the checks find faults planted on purpose |
| `clean_environment_reproduction.txt`, `regenerated_sessions.txt` | Regenerated sessions compared byte for byte |
| `generation_manifest.csv` | All 1,112 generated sessions: released, rejected with reason, replaced |
| `package_check_*.txt`, `leakage_*.txt` | Package and leakage checks of each edition |
| `per_session_checks.txt`, `flagged_sessions.txt`, `twin_pairs.txt`, `replay_origin.txt` | Independent checks of the full edition |

`leakage` means shared content between partitions. No acceptance limit was changed after a validation result was known.
