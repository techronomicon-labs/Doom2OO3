"""Run the pinned 24 Nov lighting shots without modifying the retained baseline."""
import argparse
import importlib.util
import json
import re
import shutil
from hashlib import sha256
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
GAMES = ("DoomII", "DBP50")
BASELINES = {"stock": "profiles/vanillalike.ini",
             "2oo3": "profiles/evaluation-build-source.ini"}
def digest(path):
    with path.open("rb") as f:
        h = sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
        return h.hexdigest()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("assets", "stock-exe", "enhanced-exe", "output"):
        p.add_argument("--" + flag, required=True, type=Path)
    p.add_argument("--enhanced-profile", type=Path)
    p.add_argument("--baseline-images", type=Path,
                   help="Extracted original baseline; reuses the stock frames without rerendering them.")
    p.add_argument("--pilot", action="store_true", help="Run a subset made from the unchanged selected poses.")
    p.add_argument("--run", action="store_true", help="Without this flag, only verify inputs and print the plan; no rendering or writes.")
    args = p.parse_args()
    assets = args.assets.resolve()
    engines = {"stock": args.stock_exe.resolve(), "2oo3": args.enhanced_exe.resolve()}
    output = args.output.resolve()
    baseline = args.baseline_images.resolve() if args.baseline_images else None
    if output.exists() or output.is_relative_to(ROOT):
        p.error("--output must be a new directory outside the handover folder")
    if baseline and output.is_relative_to(baseline):
        p.error("--output cannot be inside --baseline-images")
    if baseline and not baseline.is_dir():
        p.error("--baseline-images must be an existing extracted baseline folder")
    profiles = {v: (ROOT / f).resolve() for v, f in BASELINES.items()}
    if args.enhanced_profile:
        profiles["2oo3"] = args.enhanced_profile.resolve()
    scene_path = ROOT / "setup/selected-scenes.json"
    manifest = json.loads(scene_path.read_text(encoding="utf-8"))
    wads = [assets / "1v9/DOOM2.WAD", assets / "DBP50.wad"]
    packs = [assets / f"{g}-{f}.pk3" for g in GAMES for f in ("NormalPBR", "SpritePBR-v2")] + [assets / "Local-Flashlight.pk3"]
    files = [scene_path, *wads, *packs, *profiles.values(), *engines.values()]
    for path in files:
        if not path.is_file():
            p.error(f"missing input: {path}")
    hashes = {str(path): digest(path) for path in files}
    receipts = ROOT / "baseline" / "poses"
    if args.pilot:
        # Use actual final camera poses, not the abandoned scout locations.
        want = {"DoomII": ("MAP01", "MAP02", "MAP12"), "DBP50": ("MAP01", "MAP14")}
        manifest = {g: {k: v for k, v in manifest[g].items() if k in want[g]} for g in GAMES}
    # Build the full running ID stream before subsetting; camera IDs stay identical.
    original = json.loads(scene_path.read_text(encoding="utf-8"))
    baseline_qa = json.loads((ROOT / "baseline/qa.json").read_text(encoding="utf-8"))
    from PIL import Image
    qa_frames = {}
    for row in baseline_qa["scenes"]:
        for _variant, metrics in row.get("frames", {}).items():
            if "path" in metrics and "decoded_rgb_sha256" in metrics:
                qa_frames[metrics["path"]] = metrics["decoded_rgb_sha256"]
    plan = {"output": str(output), "pilot": args.pilot, "size": [1920, 1080],
            "source_path_sha256": hashes, "reuse_baseline_stock": str(baseline) if baseline else None,
            "pairs": {g: sum(map(len, manifest[g].values())) for g in GAMES}}
    stock_sources = []
    if baseline:
        for g in GAMES:
            for name, group in manifest[g].items():
                for n in range(1, len(group) + 1):
                    rel = f"{g}/{name}/{n:02}-stock.png"
                    src = baseline / rel
                    if not src.is_file():
                        p.error(f"missing stock baseline frame: {rel}")
                    with Image.open(src) as img:
                        assert img.size == (1920, 1080), f"wrong baseline dimensions: {rel}"
                        expected = qa_frames.get(rel)
                        if not expected or sha256(img.convert("RGB").tobytes()).hexdigest() != expected:
                            p.error(f"stock frame does not match archived QA fingerprint: {rel}")
                    stock_sources.append((src, rel))
    print(json.dumps(plan, indent=2), flush=True)
    if not args.run:
        return
    if sys.platform != "win32":
        p.error("the original capture backend launches Windows Vulkan runtimes")
    output.mkdir(parents=True, exist_ok=False)
    setup = output / "setup"
    setup.mkdir()
    (setup / "rerun-inputs.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    (setup / "selected-scenes.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    if stock_sources:
        for src, rel in stock_sources:
            dest = output / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
    spec = importlib.util.spec_from_file_location("retained_capture", ROOT / "setup/capture.py")
    cap = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cap)
    cap.SETUP, cap.OUTPUT, cap.WORKSPACE, cap.IWAD = setup, output, assets, wads[0]
    cap.EVALUATION = ROOT / "profiles"
    cap.TEST_PROFILE, cap.TEST_ENGINE, cap.STOCK_ENGINE = profiles["2oo3"], engines["2oo3"], engines["stock"]
    for game in GAMES:
        all_rows = [(map_name, number, spot) for map_name, spots in original[game].items()
                    for number, spot in enumerate(spots, 1)]
        scenes = [dict(spot, id=i, game=game, map=map_name, number=number)
                  for i, (map_name, number, spot) in enumerate(all_rows, 1)
                  if map_name in manifest[game]]
        prior = {}
        for variant in ("stock", "2oo3"):
            raw = json.loads((receipts / game / f"{variant}.json").read_text(encoding="utf-8"))
            prior[variant] = {int(key): tuple(pose) for key, pose in raw.items()}
        results = {}
        for variant in ("stock", "2oo3"):
            if variant == "stock" and baseline:
                ids = {scene["id"] for scene in scenes}
                results[variant] = {k: v for k, v in prior[variant].items() if k in ids}
            else:
                results[variant] = cap.run(game, scenes, "final", variant, (1920, 1080))
            # Camera geometry must match the old evidence. Transition tics can vary
            # slightly; compare in lockstep between this run's two actual modes below.
            for scene in scenes:
                k = scene["id"]
                got, old = results[variant][k], prior[variant][k]
                if got[0] != old[0] or got[2:] != old[2:]:
                    raise RuntimeError(f"historical camera mismatch: {game} scene {k}, {variant}: {got} vs {old}")
        if not baseline:
            cap.verify_matched_poses(game, scenes, results)
    import subprocess
    subprocess.run([sys.executable, str(ROOT / "setup/gallery.py"),
                    "--root", str(output), "--size", "1920", "1080"], check=True)

if __name__ == "__main__":
    main()
