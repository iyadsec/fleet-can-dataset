# 8. Comparison with existing automotive CAN datasets

| # | Dataset | Src | Veh | Fleet | Inj | Camp | Ctrl | IDs | Fid | Ref |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | HCRL OTIDS | R | 1 | No | RT | No | No | 45 (O) | n.r. | (Lee et al., 2017) |
| 2 | HCRL Car-Hacking | R | 1 | No | RT | No | No | 27 (O) | n.r. | (Song et al., 2020) |
| 3 | HCRL Survival | R | 3 | No | RT | No | No | n.r. | n.r. | (Han et al., 2018) |
| 4 | HCRL Challenge 2020 | R | 1 | No | RT | No | No | n.r. | n.r. | (Kang et al., 2021) |
| 5 | SynCAN | S | – | No | Off | No | No | 10 (P) | n.r. | (Hanselmann et al., 2020) |
| 6 | ROAD | R | 1 | No | Mix | No | No | 106 (M) | PE | (Verma et al., 2024) |
| 7 | can-train-and-test | R | 4 | No | Mix | No | No | n.r. | n.r. | (Lampe and Meng, 2024) |
| 8 | CAN-MIRGU | R | 1 | No | Mix | No | Partly | 56 (P, M) | PE | (Rajapaksha et al., 2024) |
| 9 | X-CANIDS | R | 1 | No | Off | No | No | n.r. | n.r. | (Jeong et al., 2024) |
| 10 | CICIoV2024 | R | 1 | No | RT | No | No | n.r. | n.r. | (Neto et al., 2024) |
| 11 | AutoHack | R | 1 | No | RT | No | Partly | 117 (M) | PE | (Song et al., 2026) |
| 12 | Earlier fleet set | S | 20–200 | Yes | Sim | Yes | n.r. | n.r. | n.r. | (FleetCAN-Sim 3.0, 2026) |
| 13 | **FleetCAN-Sim** | **S** | **20–200** | **Yes** | **Sim** | **Yes** | **Yes** | **79 / 5–17 (M)** | **IV** | This work |

Src: R real, S simulated or synthetic. Veh: vehicles. Fleet: vehicles observed together. Inj: attack injection (RT real time, Off offline, Mix both, Sim in the simulated bus). Camp: coordinated campaigns and look-alike attacks. Ctrl: matched attack-free controls. IDs: benign identifiers (P published, O published by others, M measured by us with one program). Fid: evidence of fidelity (PE physical effects, IV compared under fixed limits with real recordings not used for building, n.r. not reported). For FleetCAN-Sim, 79 is the detailed type and 5–17 the lightweight profiles.

Collections without attacks are not listed: commaCarSegments (about 230 car platforms) (comma.ai, 2024) and CANdid (10 vehicles) (Howson et al., 2025).

## How to read it

- **What only real datasets provide:** real control units, physical effects of attacks, several buses, diagnostic protocols. FleetCAN-Sim has none of these. AutoHack verified the physical effect of every attack; ROAD and CAN-MIRGU document effects.
- **What FleetCAN-Sim provides:** vehicles observed together with imperfect clocks, labelled campaigns, look-alike attacks and matched twins. Among the datasets we examined, only an earlier synthetic fleet dataset (FleetCAN-Sim 3.0, 2026), on whose generator this work builds, also has fleets and campaigns.
- **Identifier counts** are for normal traffic only. AutoHack's published 2,048 identifiers include fuzzing over the whole range; its normal main-bus traffic has 117.
- **Detection scores must not be compared across datasets.** AutoHack scores single frames, FleetCAN-Sim scores vehicle-seconds at a fixed false-alarm rate, and no conversion between them is exact.

## References

- FleetCAN-Sim 3.0: synthetic multi-vehicle CAN intrusion dataset with coordinated campaigns. Public dataset release, 2026. CC BY 4.0.
- comma.ai. commaCarSegments. *Hugging Face Datasets, https://huggingface.co/datasets/commaai/commaCarSegments*, 2024.
- Han, Mee Lan; Kwak, Byung Il; Kim, Huy Kang. Anomaly intrusion detection method for vehicular networks based on survival analysis. *Vehicular Communications*, 2018, vol. 14, pp. 52–63, doi:10.1016/j.vehcom.2018.09.004.
- Hanselmann, Markus; Strauss, Thilo; Dormann, Katharina; Ulmer, Holger. CANet: An Unsupervised Intrusion Detection System for High Dimensional CAN Bus Data. *IEEE Access*, 2020, vol. 8, pp. 58194–58205, doi:10.1109/ACCESS.2020.2982544.
- Howson, Tomas; Rohl, Alexander; Roughan, Matthew; White, Martin; Zanotti, James. CANdid -- An Open-Access Annotated Dataset of Vehicle CAN Bus Traffic. *3rd USENIX Symposium on Vehicle Security and Privacy (VehicleSec '25)*, 2025, pp. 27–44.
- Jeong, Seonghoon; Lee, Sangho; Lee, Hwejae; Kim, Huy Kang. X-CANIDS: Signal-Aware Explainable Intrusion Detection System for Controller Area Network-Based In-Vehicle Network. *IEEE Transactions on Vehicular Technology*, 2024, vol. 73, pp. 3230–3246, doi:10.1109/TVT.2023.3327275.
- Kang, Hyunjae; Kwak, Byung Il; Lee, Young Hun; Lee, Haneol; Lee, Hwejae; Kim, Huy Kang. Car Hacking: Attack and Defense Challenge 2020 Dataset. *IEEE DataPort*, 2021, doi:10.21227/qvr7-n418.
- Lampe, Brooke; Meng, Weizhi. can-train-and-test: A curated CAN dataset for automotive intrusion detection. *Computers & Security*, 2024, vol. 140, article 103777, doi:10.1016/j.cose.2024.103777.
- Lee, Hyunsung; Jeong, Seong Hoon; Kim, Huy Kang. OTIDS: A Novel Intrusion Detection System for In-vehicle Network by Using Remote Frame. *15th Annual Conference on Privacy, Security and Trust (PST)*, 2017, pp. 57-1–57-9, doi:10.1109/PST.2017.00017.
- Neto, Euclides Carlos Pinto; Taslimasa, Hamideh; Dadkhah, Sajjad; Iqbal, Shahrear; Xiong, Pulei; Rahman, Taufiq; Ghorbani, Ali A. CICIoV2024: Advancing realistic IDS approaches against DoS and spoofing attack in IoV CAN bus. *Internet of Things*, 2024, vol. 26, article 101209, doi:10.1016/j.iot.2024.101209.
- Rajapaksha, Sampath; Kalutarage, Harsha; Madzudzo, Garikayi; Petrovski, Andrei; Al-Kadri, M. Omar. CAN-MIRGU: A Comprehensive CAN Bus Attack Dataset from Moving Vehicles for Intrusion Detection System Evaluation. *Symposium on Vehicle Security and Privacy (VehicleSec)*, 2024, doi:10.14722/vehiclesec.2024.23043.
- Song, Hyun Min; Woo, Jiyoung; Kim, Huy Kang. In-vehicle network intrusion detection using deep convolutional neural network. *Vehicular Communications*, 2020, vol. 21, article 100198, doi:10.1016/j.vehcom.2019.100198.
- Song, Yuchan; Ahn, Sejun; Baek, Seungjin; Kim, Hyeonseong; Kim, Huy Kang; Jeon, Sanghoon. AutoHack: A Physically Verified Multi-Bus CAN Dataset for Intrusion Detection System Evaluation. *4th USENIX Symposium on Vehicle Security and Privacy (VehicleSec '26)*, 2026, pp. 237–252.
- Verma, Miki E.; Bridges, Robert A.; Iannacone, Michael D.; Hollifield, Samuel C.; Moriano, Pablo; Hespeler, Steven C.; Kay, Bill; Combs, Frank L. A comprehensive guide to CAN IDS data and introduction of the ROAD dataset. *PLOS ONE*, 2024, vol. 19, article e0296879, doi:10.1371/journal.pone.0296879.
