# Third-party licences

Checked on 24 December 2026 against the publishers' own records. This is a record of what they state, not legal advice.

## 1. Software we depend on

None is copied into this archive. Users install each package themselves.

| Package | Licence | Used for |
|---|---|---|
| Eclipse SUMO 1.28.0 (`eclipse-sumo`, `sumo-data`, `sumolib`, `traci`) | EPL-2.0 or GPL-2.0-or-later | Traffic simulation, road networks |
| python-can 4.6.1 | LGPL-3.0 | Dependency of cantools |
| cantools, argparse-addons, bitstruct, crccheck, textparser, PyYAML, pytest, pluggy, iniconfig, narwhals, fonttools, six, pytz | MIT | DBC files, configuration, tests |
| numpy, pandas, scipy, scikit-learn, joblib, threadpoolctl, cloudpickle, contourpy, cycler, kiwisolver, python-dateutil, Pygments, wrapt | BSD type (numpy also bundles 0BSD, MIT, Zlib, CC0 parts) | Computing |
| pyarrow, diskcache, tzdata, packaging, xgboost | Apache 2.0 (packaging: or BSD) | Files, benchmark |
| matplotlib, typing_extensions, pillow, pyparsing | PSF type, PSF-2.0, MIT-CMU, MIT | Figures, support |

SUMO and python-can are used as separately installed programs and libraries, unmodified. Their terms apply to them, not to this code. The six road networks are our own output of SUMO's `netgenerate`; no real map is used.

## 2. Vehicle definitions (DBC)

All DBC files were made for this project: three simple ones (`generic_vehicle*.dbc`) directly, the others by our scripts. We found no file taken from opendbc or a manufacturer. We compared them with the Toyota files of opendbc:

- The detailed vehicle's identifiers were drawn at random. 11 of its 93 numbers also occur there, as chance predicts (about 8); names and content are different.
- Three message names of lightweight profile C (`ENGINE_DATA`, `WHEEL_SPEEDS`, `VEHICLE_DYNAMICS`) and one of profile A (`STEERING`) also occur in opendbc. They are generic terms.

## 3. Real recordings

**None is included or redistributed.** Only statistics computed from them are used.

| Source | Role | Licence as stated by the publisher |
|---|---|---|
| commaCarSegments | Calibration, development, validation | MIT (Hugging Face page) |
| ROAD | Calibration; transfer test | CC BY 4.0 (Zenodo 10462796) |
| AutoHack | Validation only | CC BY 4.0 (Zenodo 20321379) |
| can-train-and-test | Calibration; transfer test | CC BY 4.0 (DTU Data, 10.11583/DTU.24805533, version 2 of November 2026). We used the authors' earlier Bitbucket copy, where we found no licence |
| CAN-MIRGU | Calibration (one file); transfer test | CC BY 4.0 (UCI, 10.24432/C5H911). The authors' GitHub and Drive copies, which we used, state none |
| HCRL/OCSLab 2019 challenge | Calibration of timing; transfer test | **No licence stated.** The publisher offers it free of charge |

## 4. Code used but not included

| Code | Licence | Treatment |
|---|---|---|
| opendbc, commit 8ce7a970 | MIT | Decoded signals of real cars; users obtain it themselves |
| AutoHack benchmark code | Its archive has no licence file; its Zenodo record states CC BY 4.0 | Run unmodified for one benchmark. **Not included**; two of our scripts call the user's own copy |
