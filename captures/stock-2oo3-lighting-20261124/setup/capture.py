"""Run fixed-camera captures through stock VKDoom and the saved 2oo3 test build."""

import argparse
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image


SETUP = Path(__file__).resolve().parent
OUTPUT = SETUP.parent
REPO = OUTPUT.parents[1]
WORKSPACE = REPO.parent
EVALUATION = REPO / "captures/doom2oo3-evaluation-lighting-final-20261121-01/profiles"
TEST_PROFILE = EVALUATION / "evaluation-build-source.ini"
TEST_ENGINE = REPO / "build/merged-master-capture-source/build/windows/RelWithDebInfo/vkdoom.exe"
STOCK_ENGINE = Path("C:/ShadeDoomVK/upstream-comparison/20261107/runtime-stock-01/vkdoom.exe")
IWAD = WORKSPACE / "1v9/DOOM2.WAD"
PILOT = {"DoomII": {
    "MAP01": [{"x": 381, "y": 1110, "yaw": 90, "pitch": -14, "label": "Yellow corridor strips"},
              {"x": -103, "y": 1050, "yaw": 90, "pitch": 6, "label": "Entryway guards", "flashlight": True}],
    "MAP02": [{"x": 1817, "y": 1082, "yaw": 180, "pitch": -12, "label": "Underhalls fluorescents"}],
}, "DBP50": {
    "MAP01": [{"x": 939, "y": -746, "yaw": 90, "pitch": 6, "label": "Passage column", "flashlight": True}],
}}
POSE_LOG = re.compile(r"^COMPARE_POSE (\d+) (\w+) (\d+) (-?[\d.]+) (-?[\d.]+) (-?[\d.]+) "
                      r"(-?[\d.]+) (-?[\d.]+) (\d+)$", re.MULTILINE)
SKY_MATERIALS = re.compile(rb"(?im)^material\s+(?:flat|texture)\s+(?:F_)?R?SKY[123]\s*\{[^\r\n]*\}\r?\n")


def use_original_skies(source, destination):
    """Keep the WAD's painted skies out of the world-material shader path."""
    with ZipFile(source) as original, ZipFile(destination, "w") as capture:
        for entry in original.infolist():
            data = original.read(entry)
            if entry.filename.upper() == "GLDEFS":
                data, removed = SKY_MATERIALS.subn(b"", data)
                if removed != 7:
                    raise RuntimeError(f"Expected seven known sky entries in {source}, found {removed}")
            capture.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=1)


def write_camera_pack(path, scenes, enhanced):
    cases = []
    for scene in scenes:
        x, y, yaw, pitch = (float(scene[key]) for key in ("x", "y", "yaw", "pitch"))
        lift = float(scene.get("lift", 0))
        beam = str(bool(scene.get("flashlight", scene["game"] == "DBP50"))).lower()
        cases.append(f'''        case {scene['id']}:
            if (level.MapName != "{scene['map']}") return;
            point = ({x}, {y});
            yaw = {yaw}; pitch = {pitch}; lift = {lift}; flashlight = {beam};
            break;''')
    lamp = ""
    if enhanced:
        lamp = '''        let lamp = SDVKLocalFlashlightHandler(EventHandler.Find("SDVKLocalFlashlightHandler"));
        if (lamp != null) lamp.Enabled[0] = flashlight;
'''
    script = '''version "4.10"
class ComparisonCamera : EventHandler
{
    int lastPose;

    override void WorldTick()
    {
        if (level.time < 3 || players[0].mo == null) return;
        let option = CVar.GetCVar('compare_pose');
        int pose = option.GetInt();
        if (pose == 0 || pose == lastPose) return;

        Vector2 point;
        double yaw, pitch, lift;
        bool flashlight;
        switch (pose)
        {
POSES
        default: return;
        }
        let player = players[0].mo;
        let sector = level.PointInSector(point);
        player.Vel = (0, 0, 0);
        player.SetOrigin((point.x, point.y, sector.floorplane.ZatPoint(point) + lift), false);
        player.A_SetAngle(yaw);
        player.A_SetPitch(pitch);
        player.ClearInterpolation();
LAMP
        level.SetFrozen(true);
        lastPose = pose;
        Console.Printf("COMPARE_POSE %d %s %d %.2f %.2f %.2f %.2f %.2f %d", pose,
            level.MapName, level.time, player.Pos.X, player.Pos.Y, player.Pos.Z,
            player.Angle, player.Pitch, int(flashlight));
    }
}
'''.replace("POSES", "\n".join(cases)).replace("LAMP", lamp.rstrip())
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("MAPINFO", 'GameInfo { AddEventHandlers = "ComparisonCamera" }\n')
        archive.writestr("CVARINFO", "server noarchive int compare_pose = 0;\n")
        archive.writestr("ZSCRIPT", script)


def run(game, scenes, phase, variant, size):
    enhanced = variant == "2oo3"
    work = SETUP / "runs" / phase / game / variant
    work.mkdir(parents=True, exist_ok=True)
    (work / "saves").mkdir(exist_ok=True)
    profile = work / "capture.ini"
    source_profile = TEST_PROFILE if enhanced else EVALUATION / "vanillalike.ini"
    fullscreen = size == (1920, 1080)
    profile.write_text(re.sub(r"(?m)^vid_fullscreen=.*$", f"vid_fullscreen={str(fullscreen).lower()}",
                              source_profile.read_text(encoding="utf-8")), encoding="utf-8")
    pack = work / "camera.pk3"
    write_camera_pack(pack, scenes, enhanced)

    def quoted(path):
        return f'"{path.as_posix()}"'

    previous = None
    shots = []
    destinations = []
    for index, scene in enumerate(scenes):
        sequence = work / f"shot-{index:03}.cfg"
        folder = (OUTPUT if phase == "final" else SETUP / phase) / game / scene["map"]
        folder.mkdir(parents=True, exist_ok=True)
        destination = folder / f"{scene['number']:02}-{variant}.png"
        shot = work / f"frame-{index:03}.png" if phase == "final" else destination
        shot.unlink(missing_ok=True)
        shots.append(shot)
        destinations.append(destination)
        commands = [f"compare_pose {scene['id']}"]
        if scene["map"] != previous:
            if previous is not None:
                commands.append(f"map {scene['map']}")
            commands.append("wait 40")
        else:
            commands += ["wait 17"]
        commands += [f"screenshot {quoted(shot)}", "wait 4"]
        commands += ["quit" if index + 1 == len(scenes) else f"exec {quoted(work / f'shot-{index + 1:03}.cfg')}"]
        sequence.write_text("; ".join(commands) + "\n", encoding="ascii")
        previous = scene["map"]

    width, height = map(str, size)
    exe = TEST_ENGINE if enhanced else STOCK_ENGINE
    addons = [WORKSPACE / "DBP50.wad"] if game == "DBP50" else []
    if enhanced:
        prefix = "DBP50" if game == "DBP50" else "DoomII"
        world_materials = WORKSPACE / f"{prefix}-NormalPBR.pk3"
        if phase in ("sky-pilot", "final"):
            local_materials = work / world_materials.name
            use_original_skies(world_materials, local_materials)
            world_materials = local_materials
        addons += [world_materials, WORKSPACE / f"{prefix}-SpritePBR-v2.pk3",
                   WORKSPACE / "Local-Flashlight.pk3"]
    argv = [exe, "-iwad", IWAD, "-file", *addons, pack, "-config", profile, "-savedir", work / "saves",
            "-stdout", "-nostartup", "-noautoload", "-noautoexec", "-nosound", "-nojoy", "-rngseed", "2002",
            "-width", width, "-height", height]
    if not fullscreen:
        argv += ["-window", "+vid_setsize", width, height]
    if phase in ("scout", "sky-pilot"):
        argv += ["+gl_precache", "false"]
    argv += ["+vid_activeinbackground", "true", "+i_pauseinbackground", "false",
            "+use_mouse", "false", "+screenblocks", "12", "+r_drawplayersprites", "false", "+crosshair", "0",
            "+con_notifylines", "0", "+show_messages", "false", "+screenshot_quiet", "true",
            "+screenshot_type", "png", "+disableautosave", "2", "+map", scenes[0]["map"], "+exec", work / "shot-000.cfg"]
    (work / "launch.json").write_text(json.dumps(list(map(str, argv)), indent=2), encoding="utf-8")
    print(f"{phase}: {game} {variant}, {len(shots)} frames", flush=True)
    with (work / "engine.log").open("wb") as log:
        result = subprocess.run(list(map(str, argv)), cwd=exe.parent, stdout=log, stderr=subprocess.STDOUT,
                                timeout=max(120, len(shots) * 12), creationflags=subprocess.CREATE_NO_WINDOW)
    log = (work / "engine.log").read_text(encoding="utf-8", errors="replace")
    poses = {int(row[0]): row[1:] for row in POSE_LOG.findall(log)}
    failures = []
    for scene, shot in zip(scenes, shots):
        if scene["id"] not in poses:
            failures.append(f"missing camera {scene['id']} {scene['map']}")
        if not shot.is_file():
            failures.append(f"missing {shot}")
            continue
        with Image.open(shot) as image:
            if image.size != size:
                failures.append(f"wrong size {image.size} in {shot}")
            image.verify()
    if result.returncode or failures:
        print("\n".join(log.splitlines()[-40:]), flush=True)
        raise RuntimeError(f"{game} {variant} exited {result.returncode}: {failures[:12]} ({work})")
    for shot, destination in zip(shots, destinations):
        if shot != destination:
            shot.replace(destination)
    (work / "captured-poses.json").write_text(json.dumps(poses, indent=2), encoding="utf-8")
    return poses


def verify_matched_poses(game, scenes, poses):
    spread = 0
    for scene in scenes:
        first, second = (result[scene["id"]] for result in poses.values())
        if first[0] != second[0] or first[2:] != second[2:]:
            raise RuntimeError(f"Camera mismatch for {game} {scene['map']}: {first}, {second}")
        spread = max(spread, abs(int(first[1]) - int(second[1])))
    if spread > 2:
        raise RuntimeError(f"{game} pose transition spread exceeds two tics: {spread}")
    print(f"Verified matching camera poses in {len(scenes)} {game} pairs (max transition spread {spread} tics)",
          flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", default="pilot")
    parser.add_argument("--scenes", type=Path)
    parser.add_argument("--size", nargs=2, type=int, default=[1920, 1080])
    parser.add_argument("--game", choices=("DoomII", "DBP50"), action="append")
    parser.add_argument("--variant", choices=("stock", "2oo3"), action="append")
    args = parser.parse_args()
    source = json.loads(args.scenes.read_text(encoding="utf-8")) if args.scenes else PILOT
    for game in args.game or tuple(source):
        scenes = []
        for map_name, spots in source[game].items():
            for number, spot in enumerate(spots, 1):
                scenes.append(dict(spot, id=len(scenes) + 1, game=game, map=map_name, number=number))
        results = {variant: run(game, scenes, args.phase, variant, tuple(args.size))
                   for variant in args.variant or ("stock", "2oo3")}
        if args.phase == "final":
            for variant in {"stock", "2oo3"} - results.keys():
                receipt = SETUP / "runs" / args.phase / game / variant / "captured-poses.json"
                if receipt.is_file():
                    results[variant] = {int(key): tuple(value) for key, value in json.loads(receipt.read_text()).items()}
        if len(results) == 2:
            verify_matched_poses(game, scenes, results)


if __name__ == "__main__":
    main()
