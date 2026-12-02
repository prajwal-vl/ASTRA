# Motion-sensor height check: FAILED

Both versions failed rules set before the test. This was only an offline replay. Nothing was added to ASTRA. See `TEST_REPORT.md`, section 11, for the results. It also covers a **new problem in the Phase 1 rules**: they isolated a working sensor in 10/10 missions when the faults were 10 s apart without the laser.

| File | Contents |
|---|---|
| `height_check.py` | The test. Its opening notes contain the pass rules, written before any missions were recorded. |
| `frozen_first.json` | Original fingerprints, saved before recording |
| `frozen.json` | Fingerprints after changing one print line. Undoing that change in memory gave the original fingerprint. |
| `results_first_attempt_print_error.txt` | Output from the first replay, which stopped on that print error |
| `recordings.txt` | All 50 flights: outcomes and the sensors the Phase 1 rules isolated |
| `recording_hashes.txt` | Fingerprints of the 50 sensor recordings, taken after the print error and before the second replay. The large recordings are in a temporary folder and may be deleted. The `record` mode can make them again. |
| `results.txt` | All 50 decisions, the pass rules and the groups |
