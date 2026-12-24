# Differences from the frozen generator

The dataset was generated with the frozen generator, commit `ef176d1114ded3f76e7e8942bb2f8bbbab6c5024`. `generator/` holds the parts of it that the release uses. Compared with that commit:

1. 10 texts that named project-internal files or steps were reworded, all listed below. 7 are comments or docstrings, 3 are description strings in functions that the released sessions do not use.
2. In six road files of an older design (`sumo/network/fcs3/`) a folder path in an XML comment was shortened.
3. Nothing else differs. The program code without comments and docstrings was compared as syntax trees and is identical apart from the strings listed.

| File | Kind | Text here (start) |
|---|---|---|
| `generator/config/attacks.yaml` | comment or docstring | are defined by the session design. |
| `generator/scripts/fcs3_design.py` | comment or docstring | session design (design document, sections 3 and 5). |
| `generator/scripts/fcs3_design.py` | comment or docstring | #      Adopted (removes the S6 metadata leak); on from |
| `generator/scripts/fcs3_design.py` | comment or docstring | # INSTANCES (D-15): |
| `generator/scripts/fcs3_design.py` | comment or docstring | main matrix |
| `generator/scripts/fcs3_design.py` | description string, not used by the released sessions | "design document of version 3.0" |
| `generator/scripts/fcs3_design.py` | description string, not used by the released sessions | "A-1" |
| `generator/scripts/fcs3_design.py` | description string, not used by the released sessions | (full generation is not started from here) |
| `generator/scripts/v31_design.py` | comment or docstring | applies the corrections of version 3.1. |
| `generator/src/version.py` | comment or docstring | (24-value descriptor, windowing, timestamps) |

Parameter files and comments mention "Stage", "Pilot" or "Amendment" with a number. These are steps of our development and validation. `docs/06_VALIDATION_PROTOCOL.md`, section 7, explains the amendments (called changes there).
