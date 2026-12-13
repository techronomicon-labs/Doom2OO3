# Handover validation, 13 December 2026

- Windows 11 / DevRig, Python 3.14 with Pillow 13.0.0 in an isolated environment.
- Ran the saved replay wrapper **without `--run`** over the full selected manifest. It found both executables, both owner WADs, all five original add-ons, both profiles and the manifest; the reported input hashes matched the retained fingerprints.
- Decoded and verified all 68 original stock PNGs against their archived RGB SHA-256 values. The plan reported 44 Doom II plus 24 DBP50 pairs, at 1920 × 1080, and no render output directory was created.
- Separately re-read every entry of the three ZIP archives and compared each against its source SHA-256. The paired archive contains all 136 final originals plus the offline gallery, review sheets and QA. No new run, changed settings, merge, or screenshot was performed.
- Scope: the exact 24 November capture workflow. Unrelated local changes on the DevRig checkout (classic demo / command trace work) were not published by this handover. Preserve that checkout separately before removing it.
