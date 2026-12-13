# DevRig capture handover: 24 November 2026

**State:** baseline complete; settings-tuned comparison not started. No new shots were rendered during the 13 December handover. This branch is a capture checkpoint, not a renderer change or merge candidate.

## What was captured

- 68 matched stock/2oo3 scene pairs (136 native 1920 × 1080 PNGs): 44 pairs across Doom II MAP01–32 and 24 across DBP50 MAP01–16.
- Device: DevRig, GeForce GTX 1650 SUPER, native Vulkan. Both arms use Doom II v1.9 and the same DBP50 PWAD where applicable, fixed RNG seed 2002, matched registered camera geometry, and the same HUD/weapon/crosshair/notification suppression. The capture-only ZScript sets the camera and freezes the actors; it does not modify the WADs.
- The enhanced executable was built from merged master `d50d6b6b234d45c72c245c722f4ad244fc892875` (tree `0646ff067001413305df684960b5fe93cc0cf4cd`). Stock is upstream VKDoom `09634479ab5bf9adf691074fffe85a006a398cd0`. **Stock means stock VKDoom with original materials/sector lighting, not the DOS renderer.** Do not substitute the later PR #216 evaluator without making it a named separate experiment.
- The original world packs receive a **capture-only** transformation that strips exactly seven known sky material declarations, to retain the original painted skies. Do not apply the transform twice or change this while tuning unrelated settings.
- [Original QA](baseline/qa.json) reports zero errors and one warning: stock DBP50 MAP14 view 01 has over 97% of luminance values below 16. Keep this warning and preserve the shot. No additional acceptance claim is made.
- [Exact angle manifest](setup/selected-scenes.json), [raw pose receipts](baseline/poses), [historical enhanced settings](profiles/evaluation-build-source.ini), [stock settings](profiles/vanillalike.ini), [capture script](setup/capture.py), [gallery script](setup/gallery.py), [original provenance](setup/provenance.txt), and [SHA-256 of the original input files](ORIGINALS.sha256) are committed here. Scout scripts and manifests are preserved for history; use the selected manifest, not the scouts, for a matched repeat.

## Inputs and private archives

The replay script accepts explicit paths; it does not require the old scratch checkout or reconstruct cameras. Supply your own Doom II v1.9 IWAD under `ASSETS/1v9/DOOM2.WAD` and DBP50 under `ASSETS/DBP50.wad`. **There are no WADs in this branch or in the retention archives.** Keep your licensed WADs separately. The exact five add-on PK3s go directly under ASSETS. [Asset fingerprints](INPUTS.sha256) allow checking the old inputs even if restored under new paths. Rebuilding source from the pinned commits is a fallback, not a claim of byte-identical binaries or packages.

Owner-only retention copies were made outside the Doom scratch trees. Keep the archives below, or verify an independent backup of them, before deleting historical build/capture directories. The first contains the final PNG pairs, sheets, QA and offline gallery; unselected scouts and transient build output are not part of that archive. The second contains both executable runtimes plus their companion libraries and engine packages. The third contains the original generated material and flashlight packages, not their already sky-stripped staging copies. Each ZIP contains a SHA256SUMS checked against its original files. Exact ZIP fingerprints are in [ARCHIVES.sha256](ARCHIVES.sha256). No private download links are stored in this public repository.

- `Doom2OO3-paired-1080p-baseline-20261124.zip`
- `Doom2OO3-capture-runtimes-20261124.zip`
- `Doom2OO3-capture-addons-20261124.zip`

## Resume on Windows

1. Restore the three archives to separate folders: `baseline`, `runtimes`, `assets`. Add only the two owner-provided WADs to the assets paths above. Check the hashes, including the two executable files. Use the locally provided Python 3 with Pillow (`py -m pip install pillow` in a new virtual environment if absent).
2. Make a copy of the enhanced INI (e.g. `enhanced-tuned.ini`) and record exactly which settings change and why. Keep stock settings fixed. The launcher suppresses HUD and input, and controls the dimensions. Do not tune by modifying the original baseline profile or the camera manifest. Per-shot flashlight state is controlled by the scene manifest.
3. From this directory, set the five paths below. The command **without** `--run` is a non-rendering preflight: it hashes inputs, validates the chosen stock image fingerprints, and prints the plan. `--output` must not already exist. Wait for an explicit request to launch the game.

```powershell
$assets = 'C:\Capture\assets'
$runtimes = 'C:\Capture\runtimes'
$baseline = 'C:\Capture\baseline'
$profile = 'C:\Capture\enhanced-tuned.ini'
$out = 'C:\Capture\tuned-pilot-01'
$replay = @('--assets', $assets,
            '--stock-exe', "$runtimes\stock\vkdoom.exe",
            '--enhanced-exe', "$runtimes\2oo3\vkdoom.exe",
            '--baseline-images', $baseline,
            '--enhanced-profile', $profile,
            '--output', $out, '--pilot')
py -B .\replay.py @replay
```

4. After authorization, use the same command with `--run` for the pilot: Entryway, Underhalls, the Factory, DBP50 MAP01 and the dark MAP14 case, all from the real final manifest. The original stock PNGs are copied, not rerendered, when `--baseline-images` is supplied and their decoded RGB hashes match historical QA. Set display to 1920 × 1080 for this native fullscreen workflow. Review output and exact settings before running the full set.
5. For the full run choose another new output directory, remove `--pilot`, and use `--run` only after agreeing the settings. To recapture stock as well, omit the corresponding `--baseline-images` argument and path. Preserve old and new directories. An actual run validates poses against the original receipts and writes a gallery, sheets, and QA. Compare identically named old-enhanced and tuned-enhanced frames against the unchanged stock; look for unnoticed darkening/clipping, changed pose/framing, sky changes and accidental HUD. No proof of physical acceptance follows merely from rendering successfully.
6. Keep the settings diff, input hash record, matched pose receipts and any warnings with the final comparison. This new path-based wrapper is an adapter around the historical code; the 13 December task did not launch or qualify a new capture.

### Prompt for next time

> Open the Doom2OO3 DevRig capture handover. Restore its original paired frames, two Windows renderer runtimes and five add-ons, plus my original WADs. Verify the per-file hashes and run preflight only. Ask for my intended settings or apply only the settings I specify to a new enhanced INI. Leave stock, selected-scenes.json and the old captures untouched.

> Run the handover's matched pilot only. Reuse the preserved stock frames and compare original-enhanced versus tuned-enhanced at the same poses. Show me the settings diff, the five map checks and any failures or caveats. Do not launch the full campaign until asked.

> Run the full 68-pair follow-up into a new folder with the agreed INI, same scenes/resolution, and original stock frames. Keep exact hashes and QA. Preserve the original capture and publish the handover evidence separately.
