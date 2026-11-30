# Path-sanitized four-room survey

Historical path-sanitized metadata and diagnostics from 20 separate captures: five each in the kitchen, office, living room, and bedroom. **Exploratory data, not validated reverberation measurements.** No accepted T20 or room/furnishing ranking is supplied.

**Audio is no longer tracked in the current revision.** All 140 raw/derived WAV files were kept locally and excluded from version control. The export manifest and verification files below document the original complete snapshot, not the files available in a fresh clone today. They have not been rewritten to imply that a partial checkout is complete. Reanalysis requires separately supplied audio.

**Earlier Git commits still contain the recordings.** Ignore rules and removal from the latest revision do not erase that history or make the existing repository safe to publish as audio-free.

## Contents

- `captures/<room>/P1/as-is/run-NNN/`: archived acquisition settings, sanitized metadata/status/notes, and provisional impulse-recovery diagnostics. The raw and recovered WAVs remain local/ignored.
- `captures/<room>/P1/as-is/volume-*.json`: output-volume restoration audits.
- `evidence/<room>/`: capture plans/logs, integrity checks, local review scripts, waveform plots, findings, and operator follow-up where available.
- `screens/<room>/run-NNN/`: exploratory decay-quality screens. Numerical fits here are **unvalidated diagnostics**, not accepted room results.
- `tools/inspect_decay_quality.py`: the exploratory screening helper, not a production reverberation estimator. Review helpers use NumPy, SciPy, and Matplotlib; those diagnostic dependencies are not added to the capture CLI's runtime dependencies.
- `export-manifest.json`: original and exported SHA-256 digests for the copied files.
- `export-verification.json`: post-export capture, analysis, provenance, and path-scan checks.

All runs use a 10-second low-to-high 200–8000 Hz sweep at 48 kHz, −18 dBFS digital peak and 50% system output, with two seconds recorded before and five seconds afterward. Captures are separate, with three-second gaps. Output volume/mute restoration was verified; microphone gain was unchanged. macOS volume percentages are not calibrated SPL.

## Privacy and provenance

This is a **path-sanitized export, not fully anonymized data**. Inclusion in this repository was explicitly approved after discussing raw-audio and metadata risks; repository visibility was not changed.

- Identifying absolute repository paths were replaced by repository-relative export paths. Home-directory paths outside the repository, if present, use `<HOME>`.
- Original local files were not modified. Local WAV files retain their exact original bytes. No speech detection or audio redaction was performed for the original export. A later local automated speech screen found no clear speech but produced likely sweep-related false positives; this is not a listening audit or proof of privacy safety. Incidental sounds could remain in historical audio.
- Room labels, timestamps, device names, technical settings, review observations, and limited operator notes remain. Kitchen P1 was identified as the kitchen table; exact geometry/orientation and other room surfaces are not documented. P1 is a digital label, not proof of a physical marker or verified position restoration.
- Exported text files can differ from their originals. Embedded hashes that refer to transformed exported files were updated transitively, including capture status and analysis provenance. The manifest records both original and exported digests; do not present sanitized metadata as byte-identical original acquisition evidence.
- Historical source-code hashes, capture/analysis versions, and timestamps remain historical. Exporting the files does not mean measurements were made with the latest repository revision.
- Generated WAV containers were checked for metadata chunks; exported PNG metadata contained only Matplotlib version and image resolution. A targeted path/secret-pattern scan found no remaining identifying paths or matches. This is not a guarantee of anonymity or a comprehensive secret/audio audit.

Treat this directory as an immutable snapshot. Reanalyze a private copy outside this tracked tree: new analysis can write identifying absolute paths. Future measurements/exports require separate review and approval; this snapshot is not a blanket exception for local data. Git history retains committed recordings even if they are later removed from the working tree.

## Review status

All 20 captures completed without clipping or callback flags and passed file-integrity checks. All individual impulse recoveries completed. Separate repeats were retained without averaging, trimming, or formal exclusions.

| Room | Review observation |
| --- | --- |
| Kitchen | Main decays agree; run 003 has a modest late 2 kHz bump and 4 kHz background varies. |
| Office | Main decays agree; run 004 has a late 4 kHz energy-rise flag. |
| Living room | Runs 004/005 have lower overall raw levels; run 005 has a clear late high-frequency energy-rise flag. The operator reported possible background noise, not a confirmed timing/source. Its high-frequency quantitative interpretation is withheld pending review. |
| Bedroom | Main decays agree; no major repeat-specific late-tail anomaly identified. |

Successful capture, repeatability, and hash checks do not establish acoustic validity. Noise-biased integration, early/direct-sound curvature, microphone processing, clock behavior, physical channel mapping, and placement reproducibility remain limitations. The local diagnostic screens do not implement a validated acceptance procedure. A later return capture may be necessary.

REW was not used for these survey conclusions. Historical comparisons mentioned in the retained notes may refer to earlier, unexported setup evidence; those earlier recordings are outside this snapshot.
