"""Build a camera candidate list from campaign captures and WAD geometry."""

from collections import Counter
from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, radians, sin
from pathlib import Path
from struct import iter_unpack, unpack_from
import json
import re
import sys

import numpy as np


HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
sys.path.insert(0, str(PROJECT / "tools/doom2_showcase"))
from stageb_layout import MapGeometry  # noqa: E402


ROOT = PROJECT.parent
BUILD = PROJECT / "build"
MONSTERS = {
    7: ("Spider Mastermind", 72, 3.1), 9: ("shotgun guard", 33, 1.1),
    16: ("Cyberdemon", 63, 3.2), 58: ("spectre", 28, 1.1),
    64: ("Arch-vile", 38, 2.2), 65: ("chaingunner", 34, 1.3),
    66: ("revenant", 37, 1.8), 67: ("mancubus", 39, 2.0),
    68: ("arachnotron", 44, 2.0), 69: ("Hell knight", 42, 1.7),
    71: ("pain elemental", 48, 1.7), 84: ("SS guard", 33, 1.1),
    3001: ("imp", 34, 1.3), 3002: ("demon", 32, 1.4),
    3003: ("Baron of Hell", 43, 1.9), 3004: ("zombieman", 33, 1.0),
    3005: ("cacodemon", 43, 1.8), 3006: ("lost soul", 41, 1.0),
}
PROPS = {
    34: ("candlestick", 12, 1.3), 35: ("candelabra", 30, 2.3),
    44: ("blue torch", 61, 2.5), 45: ("green torch", 61, 2.5),
    46: ("red torch", 61, 2.5), 55: ("short blue torch", 42, 2.2),
    56: ("short green torch", 42, 2.2), 57: ("short red torch", 42, 2.2),
    70: ("burning barrel", 37, 2.7), 85: ("tech lamp", 59, 2.4),
    86: ("short tech lamp", 42, 2.3), 2028: ("floor lamp", 48, 2.0),
    2035: ("explosive barrel", 24, 0.6),
}
FIXTURE = re.compile(r"LITE|LIGHT|FIRE|LAMP|LAVA|GLOW|FLAM|CAND|NEON|BRICKLIT|BLAK|SIGN|^FLAT2$|^CEIL1_[23]$")
MAP_LUMPS = ("THINGS", "LINEDEFS", "SIDEDEFS", "VERTEXES", "SEGS", "SSECTORS", "NODES", "SECTORS")


@dataclass(frozen=True)
class FocalPoint:
    x: int
    y: int
    z: int
    label: str
    kind: str
    weight: float


def read_maps(path):
    content = path.read_bytes()
    _, count, offset = unpack_from("<4sii", content)
    entries = [(name.rstrip(b"\0").decode("ascii"), start, length)
               for start, length, name in iter_unpack("<ii8s", content[offset:offset + count * 16])]
    for index, (name, _, _) in enumerate(entries):
        if not re.fullmatch(r"MAP\d\d", name):
            continue
        lumps = {tag: content[start:start + length] for tag, start, length in entries[index + 1:index + 9]}
        if tuple(lumps) != MAP_LUMPS:
            raise ValueError(f"Unexpected map format in {path.name} {name}")
        yield name, lumps


class SpatialMap:
    def __init__(self, lumps):
        self.geometry = MapGeometry(lumps)
        self.cells = self.geometry.sectors
        self.things = list(iter_unpack("<hhhhh", lumps["THINGS"]))
        self.start = next(item for item in self.things if item[3] == 1)
        segs = list(iter_unpack("<HHHHHH", lumps["SEGS"]))
        self.leaf_sectors = []
        for count, first in iter_unpack("<HH", lumps["SSECTORS"]):
            seg = next(seg for seg in segs[first:first + count] if seg[3] < len(self.geometry.lines))
            side = self.geometry.lines[seg[3]][5 + seg[4]]
            self.leaf_sectors.append(self.geometry.sides[side][-1])
        self.nodes = [(node[0], node[1], node[2], node[3], node[-2], node[-1])
                      for node in iter_unpack("<hhhhhhhhhhhhHH", lumps["NODES"])]
        self.ends = np.array([(self.geometry.vertices[a], self.geometry.vertices[b])
                              for a, b, *_ in self.geometry.lines], dtype=float)
        self.ax, self.ay = self.ends[:, 0, :].T
        self.dx, self.dy = (self.ends[:, 1, :] - self.ends[:, 0, :]).T
        self.openings = np.array([self.opening(front, back)
                                  for *_, front, back in self.geometry.lines])

    def opening(self, front, back):
        if front == 65535 or back == 65535:
            return 32767, -32768
        one, two = (self.cells[self.geometry.sides[side][-1]] for side in (front, back))
        return max(one.floor, two.floor), min(one.ceiling, two.ceiling)

    def sector(self, x, y):
        index = len(self.nodes) - 1
        if index == -1:
            return self.leaf_sectors[0]
        while not (index & 32768):
            nx, ny, dx, dy, direct, back = self.nodes[index]
            index = back if (y - ny) * dx > (x - nx) * dy else direct
        return self.leaf_sectors[index & 32767]

    def intersections(self, x, y, vx, vy):
        den = self.dx * vy - self.dy * vx
        nonparallel = np.abs(den) > 1e-8
        den = np.where(nonparallel, den, 1)
        delta_x, delta_y = x - self.ax, y - self.ay
        travel = (self.dy * delta_x - self.dx * delta_y) / den
        side = (vy * delta_x - vx * delta_y) / den
        valid = nonparallel & (travel > 0.00001) & (side >= 0) & (side <= 1)
        return travel, valid

    def clear(self, x, y, z, anchor):
        travel, valid = self.intersections(x, y, anchor.x - x, anchor.y - y)
        crossing_z = z + travel * (anchor.z - z)
        if np.any(valid & (travel < 0.99) & ((crossing_z <= self.openings[:, 0]) |
                                             (crossing_z >= self.openings[:, 1]))):
            return False
        return True

    def depth(self, x, y, z, yaw):
        angle = radians(yaw)
        travel, valid = self.intersections(x, y, cos(angle), sin(angle))
        solid = valid & ((z <= self.openings[:, 0]) | (z >= self.openings[:, 1]))
        return min(650, np.min(travel[solid], initial=650))

    def camera_height(self, x, y):
        index = self.sector(x, y)
        cell = self.cells[index]
        if cell.ceiling - cell.floor < 60:
            return None
        if any(self.sector(x + dx, y + dy) != index for dx, dy in ((14, 0), (-14, 0), (0, 14), (0, -14))):
            return None
        if not self.geometry.contains(index, x, y):
            return None
        return cell.floor + 41

    def anchors(self):
        points = []
        for x, y, _, number, flags in self.things:
            options = MONSTERS.get(number) or PROPS.get(number)
            if not options or not flags & 4 or flags & 16:
                continue
            label, height, weight = options
            cell = self.cells[self.sector(x, y)]
            if cell.ceiling - cell.floor >= 52:
                z = min(cell.floor + height, cell.ceiling - 6)
                points.append(FocalPoint(x, y, z, label, "actor" if number in MONSTERS else "light", weight))

        # Use visible wall sections, at a slight inset on the receiving side.
        for a, b, _, _, _, front, back in self.geometry.lines:
            ax, ay = self.geometry.vertices[a]
            bx, by = self.geometry.vertices[b]
            length = hypot(bx - ax, by - ay)
            if length < 24:
                continue
            for side, neighbor, flipped in self.geometry.line_sides(front, back):
                cell = self.cells[side[-1]]
                other = self.cells[neighbor] if neighbor is not None else cell
                middle, upper, bottom = (name.rstrip(b"\0").decode("ascii") for name in (side[4], side[2], side[3]))
                bands = ((middle, cell.floor, cell.ceiling), (upper, other.ceiling, cell.ceiling),
                         (bottom, cell.floor, other.floor))
                for name, low, high in bands:
                    if high - low < 20 or not FIXTURE.search(name) or name == "BLAK":
                        continue
                    inward = -1 if flipped else 1
                    x = round((ax + bx) / 2 + (by - ay) * inward * 5 / length)
                    y = round((ay + by) / 2 - (bx - ax) * inward * 5 / length)
                    if self.sector(x, y) == side[-1]:
                        z = round((low + high) / 2)
                        points.append(FocalPoint(x, y, z, f"{name} wall detail", "light", 1.5))
        return points


def pose(x, y, yaw, pitch, label):
    return {"x": int(round(x)), "y": int(round(y)), "yaw": round(yaw % 360, 2),
            "pitch": round(pitch, 2), "label": label}


def sweep_poses():
    result = {"DoomII": {}, "DBP50": {}}
    for directory in ("issue2-campaign-shadow-map-sweep", "issue2-map-sweep-resumed", "issue2-milne-view"):
        for measurement in sorted((BUILD / directory).glob("*/view.renderer.json")):
            campaign, name, _ = measurement.parent.name.split("-")
            report = json.loads(measurement.read_text(encoding="utf-8"))
            frame = next((row["data"] for row in report["records"] if row["kind"] == "frame"), None)
            if frame is None:
                continue
            camera = frame["camera"]
            log = (measurement.parent / "engine.log").read_text(encoding="utf-8", errors="replace")
            target = re.search(r"^CAMPAIGN_TARGET (\w+) at", log, re.MULTILINE)
            label = "prior campaign framing"
            if target:
                label = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", target.group(1)) + " in native map"
            result[campaign][name] = pose(*camera["position"][:2], *camera["angles"][:2], label)
    result["DBP50"].setdefault("MAP10", pose(3016, 968, 180, 4, "Arachnotron in native map"))
    return result


def scene_candidates(layout, preferred):
    anchors = layout.anchors()
    coordinates = np.array([(point.x, point.y) for point in anchors], dtype=float)
    if not anchors:
        return []
    start_x, start_y = layout.start[:2]
    candidates = []
    anchor_order = sorted(anchors, key=lambda item: item.weight - min(3, hypot(item.x - start_x, item.y - start_y) / 1500),
                          reverse=True)
    limited = Counter()
    for point in anchor_order:
        cluster = (point.kind, round(point.x / 256), round(point.y / 256))
        if limited[cluster] >= 2:
            continue
        limited[cluster] += 1
        if sum(limited.values()) > 100:
            break
        for distance in (115, 166, 218):
            for direction in range(0, 360, 30):
                angle = radians(direction)
                x = round(point.x + cos(angle) * distance)
                y = round(point.y + sin(angle) * distance)
                z = layout.camera_height(x, y)
                if z is None or abs(z - point.z) > distance / 2.2 or not layout.clear(x, y, z, point):
                    continue
                yaw = degrees(atan2(point.y - y, point.x - x))
                pitch = -degrees(atan2(point.z - z, distance))
                depths = [layout.depth(x, y, z, yaw + shift) for shift in (-37, -20, 0, 20, 37)]
                if sum(depth < 64 for depth in depths) >= 3:
                    continue
                score = score_scene(layout, anchors, coordinates, point, x, y, z, yaw, depths)
                label = f"{point.label} under surrounding light" if point.kind == "actor" else point.label
                candidates.append((score, pose(x, y, yaw + 7, pitch, label)))

    chosen = []
    for _, candidate in sorted(candidates, key=lambda item: item[0], reverse=True):
        if all(distinct(candidate, other) for other in (*preferred, *chosen)):
            chosen.append(candidate)
        if len(chosen) == 2:
            break
    return chosen


def score_scene(layout, anchors, coordinates, point, x, y, z, yaw, depths):
    offsets = coordinates - (x, y)
    distances = np.hypot(offsets[:, 0], offsets[:, 1])
    angles = (np.degrees(np.arctan2(offsets[:, 1], offsets[:, 0])) - yaw + 180) % 360 - 180
    relevant = np.flatnonzero((distances > 42) & (distances < 315) & (abs(angles) < 37))
    others = Counter()
    for index in sorted(relevant, key=lambda index: distances[index])[:12]:
        anchor = anchors[index]
        if anchor != point and abs(anchor.z - z) < distances[index] * 0.55 and layout.clear(x, y, z, anchor):
            others[anchor.kind] += 1
    cell = layout.cells[layout.sector(x, y)]
    sector_bonus = min(0.8, (cell.ceiling - cell.floor) / 180)
    depth_bonus = min(2, sum(depths) / 900) + min(0.6, (max(depths) - min(depths)) / 450)
    mix_bonus = 0.65 if others["light" if point.kind == "actor" else "actor"] else 0
    actor_bonus = 0.17 * min(4, others["actor"])
    light_bonus = 0.18 * min(4, others["light"])
    start_x, start_y = layout.start[:2]
    return point.weight + sector_bonus + depth_bonus + mix_bonus + actor_bonus + light_bonus - min(0.8, hypot(x - start_x, y - start_y) / 2500)


def distinct(one, two):
    displacement = hypot(one["x"] - two["x"], one["y"] - two["y"])
    yaw = abs((one["yaw"] - two["yaw"] + 180) % 360 - 180)
    return displacement >= 175 or (displacement >= 87 and yaw >= 75)


def main():
    audit = BUILD / "light-audit-campaign"
    doom_poses = json.loads((audit / "poses.json").read_text(encoding="utf-8"))
    extras = json.loads((audit / "extra.json").read_text(encoding="utf-8"))
    sweep = sweep_poses()
    output = {"DoomII": {}, "DBP50": {}}
    quick = "--existing" in sys.argv
    for campaign, source in (("DoomII", ROOT / "1v9/DOOM2.WAD"), ("DBP50", ROOT / "DBP50.wad")):
        for name, lumps in read_maps(source):
            old = sweep[campaign][name]
            preferred = [old]
            if campaign == "DoomII":
                fixture = pose(*doom_poses[name])
                preferred.insert(0, fixture)
                if name in ("MAP07", "MAP21", "MAP30"):
                    preferred.reverse()
                if name == "MAP23":
                    preferred.insert(0, pose(*extras["MAP23-flame"][1]))
            layout = SpatialMap(lumps)
            generated = [] if quick else scene_candidates(layout, preferred)
            candidates = preferred + generated
            if campaign == "DBP50" and generated:
                candidates = generated + preferred
            yard = f"{name}-yard"
            if len(candidates) < 3 and campaign == "DoomII" and yard in extras:
                candidate = pose(*extras[yard][1])
                if all(distinct(candidate, other) for other in candidates):
                    candidates.append(candidate)
            if len(candidates) < 2:
                x, y, yaw = layout.start[:3]
                candidates.append(pose(x, y, yaw, 0, "campaign entrance"))
            if campaign == "DoomII" and name == "MAP30":
                candidates[0] = pose(2880, 720, 90, -31, "Icon of Sin face over the arena")
            output[campaign][name] = candidates[:3]
            print(campaign, name, output[campaign][name][0]["label"], flush=True)
    suffix = "-existing" if quick else ""
    (HERE / f"camera-candidates{suffix}.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
