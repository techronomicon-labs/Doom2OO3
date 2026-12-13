"""Verify the matched PNGs and assemble the offline comparison gallery."""

import argparse
from collections import defaultdict
from hashlib import sha256
from html import escape
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat


ROOT = Path(__file__).resolve().parent.parent
CAMPAIGNS = {"DoomII": ("Doom II", 32), "DBP50": ("DBP50", 16)}
VARIANTS = {"stock": "Stock VKDoom", "2oo3": "Doom2OO3"}


def read_scenes(manifest):
    campaigns = json.loads(manifest.read_text(encoding="utf-8"))
    expected_campaigns = set(CAMPAIGNS)
    if set(campaigns) != expected_campaigns:
        raise ValueError(f"Expected campaigns {sorted(expected_campaigns)}, found {sorted(campaigns)}")

    for campaign, (_, count) in CAMPAIGNS.items():
        maps = campaigns[campaign]
        expected_maps = {f"MAP{number:02}" for number in range(1, count + 1)}
        missing = expected_maps - maps.keys()
        extra = maps.keys() - expected_maps
        if missing or extra:
            raise ValueError(f"{campaign} map coverage: missing={sorted(missing)}, extra={sorted(extra)}")
        for map_name in sorted(maps):
            shots = maps[map_name]
            if not isinstance(shots, list) or not shots:
                raise ValueError(f"{campaign}/{map_name} has no selected scene")
            for number, scene in enumerate(shots, 1):
                if not isinstance(scene.get("label"), str) or not scene["label"].strip():
                    raise ValueError(f"{campaign}/{map_name}/{number:02} has no scene label")
                yield {
                    "campaign": campaign,
                    "map": map_name,
                    "map_title": scene.get("map_title", ""),
                    "number": number,
                    "label": scene["label"],
                    "camera": {key: scene[key] for key in ("x", "y", "yaw", "pitch")},
                    "lift": scene.get("lift", 0),
                    "flashlight": bool(scene.get("flashlight", campaign == "DBP50")),
                }


def image_metrics(image):
    luminance = ImageOps.grayscale(image)
    histogram = luminance.histogram()
    pixels = image.width * image.height
    return {
        "size": list(image.size),
        "decoded_rgb_sha256": sha256(image.tobytes()).hexdigest(),
        "mean_luminance": round(ImageStat.Stat(luminance).mean[0], 3),
        "luminance_stddev": round(ImageStat.Stat(luminance).stddev[0], 3),
        "fraction_luminance_0_to_15": round(sum(histogram[:16]) / pixels, 5),
    }


def difference_metrics(stock, enhanced):
    difference = ImageChops.difference(stock, enhanced)
    red, green, blue = difference.split()
    largest_delta = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    histogram = largest_delta.histogram()
    pixels = stock.width * stock.height
    return {
        "mean_absolute_rgb_delta": round(sum(ImageStat.Stat(difference).mean) / 3, 3),
        "fraction_pixels_changed": round((pixels - histogram[0]) / pixels, 5),
        "fraction_pixels_max_channel_delta_over_8": round(sum(histogram[9:]) / pixels, 5),
        "max_channel_delta": largest_delta.getextrema()[1],
    }


def verify_frames(root, scenes, expected_size):
    errors = []
    warnings = []
    seen_pixels = {variant: defaultdict(list) for variant in VARIANTS}
    expected_files = set()
    frame_size = expected_size

    for scene in scenes:
        frames = {}
        scene["frames"] = {}
        for variant in VARIANTS:
            relative = Path(scene["campaign"], scene["map"], f"{scene['number']:02}-{variant}.png")
            path = root / relative
            name = relative.as_posix()
            expected_files.add(name)

            try:
                with Image.open(path) as source:
                    if source.format != "PNG":
                        raise ValueError(f"expected PNG, got {source.format}")
                    source.verify()
                with Image.open(path) as source:
                    frame = source.convert("RGB")
            except (OSError, SyntaxError, ValueError) as error:
                errors.append(f"{name}: {error}")
                continue

            frames[variant] = frame
            metrics = image_metrics(frame)
            metrics["path"] = name
            scene["frames"][variant] = metrics

            if frame_size is None:
                frame_size = frame.size
            if frame.size != frame_size:
                errors.append(f"{name}: size {frame.size} differs from {frame_size}")
            if metrics["luminance_stddev"] < 0.6:
                errors.append(f"{name}: blank or almost uniform image")
            elif metrics["fraction_luminance_0_to_15"] > 0.97:
                warnings.append(f"{name}: over 97% of pixels have luminance below 16")
            seen_pixels[variant][metrics["decoded_rgb_sha256"]].append(name)

        if len(frames) == 2 and frames["stock"].size == frames["2oo3"].size:
            difference = difference_metrics(frames["stock"], frames["2oo3"])
            scene["difference"] = difference
            if difference["max_channel_delta"] == 0:
                warnings.append(f"{scene['campaign']}/{scene['map']}/{scene['number']:02}: identical pair")

    for images in seen_pixels.values():
        for paths in images.values():
            if len(paths) > 1:
                errors.append(f"Duplicate decoded frames: {', '.join(paths)}")

    actual_files = {
        path.relative_to(root).as_posix()
        for campaign in CAMPAIGNS
        for path in (root / campaign).glob("MAP*/*.png")
    }
    for extra in sorted(actual_files - expected_files):
        warnings.append(f"{extra}: screenshot outside selected scene manifest")

    return {
        "campaign_map_counts": {campaign: count for campaign, (_, count) in CAMPAIGNS.items()},
        "selected_pair_count": len(scenes),
        "decoded_frame_count": sum(len(scene["frames"]) for scene in scenes),
        "size": list(frame_size) if frame_size else None,
        "errors": errors,
        "warnings": warnings,
        "scenes": scenes,
    }


def font(size, bold=False):
    candidates = [Path("C:/Windows/Fonts", "segoeuib.ttf" if bold else "segoeui.ttf"),
                  Path("/usr/share/fonts/truetype/dejavu", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")]
    for candidate in candidates:
        if candidate.is_file():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default(size=size)


def make_contact_sheets(root, scenes, frame_size):
    folder = root / "contact-sheets"
    folder.mkdir(exist_ok=True)
    sheets = defaultdict(list)
    thumb_width = 386
    thumb_height = round(thumb_width * frame_size[1] / frame_size[0])
    margin = 30
    pair_gap = 12
    column_gap = 26
    pair_width = 2 * thumb_width + pair_gap
    row_height = thumb_height + 70
    pair_font, label_font, variant_font = font(18, True), font(18), font(14, True)
    per_page = 8

    for campaign, (title, _) in CAMPAIGNS.items():
        campaign_scenes = [scene for scene in scenes if scene["campaign"] == campaign]
        page_count = (len(campaign_scenes) + per_page - 1) // per_page
        for index in range(page_count):
            batch = campaign_scenes[index * per_page:(index + 1) * per_page]
            rows = (len(batch) + 1) // 2
            width = 2 * margin + 2 * pair_width + column_gap
            height = 115 + rows * row_height
            sheet = Image.new("RGB", (width, height), "#10151b")
            draw = ImageDraw.Draw(sheet)
            draw.text((margin, 23), f"{title}  /  Stock vs. 2oo3", font=font(34, True), fill="#f3f5f7")
            draw.text((margin, 73), f"Lighting comparisons  ·  {index + 1} of {page_count}",
                      font=font(17), fill="#b9c4cf")
            for position, scene in enumerate(batch):
                x = margin + (position % 2) * (pair_width + column_gap)
                y = 111 + (position // 2) * row_height
                header = f"{scene['map']}  /  {scene['number']:02}"
                draw.text((x, y), header, font=pair_font, fill="#f3f5f7")
                draw.text((x + draw.textlength(header, font=pair_font) + 15, y),
                          scene["label"], font=label_font, fill="#b9c4cf")
                for column, (variant, label) in enumerate(VARIANTS.items()):
                    image_x = x + column * (thumb_width + pair_gap)
                    with Image.open(root / scene["frames"][variant]["path"]) as source:
                        thumb = source.convert("RGB").resize((thumb_width, thumb_height), Image.Resampling.LANCZOS)
                    sheet.paste(thumb, (image_x, y + 28))
                    draw.text((image_x, y + 33 + thumb_height), label, font=variant_font, fill="#b9c4cf")
            relative = Path("contact-sheets", f"{campaign}-{index + 1:02}.jpg")
            sheet.save(root / relative, "JPEG", quality=93, subsampling=0, optimize=True)
            sheets[campaign].append(relative.as_posix())
    return sheets


STYLES = """
:root{color-scheme:dark;font-family:system-ui,sans-serif;background:#10151b;color:#eef1f3}
*{box-sizing:border-box}body{margin:0}a{color:inherit}img{max-width:100%;height:auto;display:block}
.wrap{width:min(1510px,100%);margin:auto;padding-inline:clamp(16px,4vw,64px)}
header{padding-block:clamp(38px,7vw,92px) 28px;border-bottom:1px solid #32404c;background:#151d25}
h1,h2,h3,h4,p{margin:0}h1{font-size:clamp(2.3rem,7vw,5.25rem);letter-spacing:-.065em;line-height:1.02}
header p{margin-top:16px;color:#c1ced9;font-size:clamp(1rem,2vw,1.2rem)}
.toplinks,.maplinks,.sheets{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.toplinks{margin-top:24px}.toplinks a,.maplinks a,.sheets a{padding:7px 10px;background:#202a33;
 border:1px solid #3c4b58;border-radius:5px;text-decoration:none}
a:hover,a:focus-visible{color:#ffe399;border-color:#f8c96e}
main{padding-block:22px 64px}.campaign{margin-top:34px}.campaign + .campaign{margin-top:66px}
h2{font-size:clamp(1.8rem,4vw,2.8rem);letter-spacing:-.04em}h3{font-size:1.35rem}h4{font-weight:600;font-size:1rem}
.sheets{margin-block:12px 15px;font-size:.9rem}.maplinks{margin-bottom:21px;font-size:.8rem}
.maplinks a{font-family:ui-monospace,monospace}.map{padding-block:22px 26px;border-top:1px solid #32404c}
.map h3 a{text-decoration:none}.scene{margin-top:11px}.scene-heading{display:flex;align-items:baseline;gap:10px;
 justify-content:space-between;flex-wrap:wrap;margin-bottom:9px}
.scene-heading p{color:#c1ced9;font-size:.86rem}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
figure{min-width:0;margin:0;background:#161e26;overflow:hidden;border:1px solid #394652;border-radius:6px}
figure a{display:block;text-decoration:none}figure img{width:100%;background:#0a0c0f}
figcaption{padding:9px 10px}figcaption a{font-size:.9rem;display:flex;justify-content:space-between;gap:8px}
figcaption span{color:#c1ced9;font-size:.8rem}footer{padding-block:20px 36px;color:#c1ced9}
.up{font-size:.9rem;margin-left:13px;color:#c1ced9;font-weight:400}
@media(max-width:520px){.pair{gap:5px}figcaption{padding:6px;font-size:.8rem}figcaption span{display:none}}
"""


def make_gallery(root, scenes, report, sheets):
    width, height = report["size"]
    scene_count = report["selected_pair_count"]
    map_count = sum(report["campaign_map_counts"].values())
    links = "".join(f'<a href="#{campaign}">{escape(title)}</a>' for campaign, (title, _) in CAMPAIGNS.items())
    blocks = [
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">",
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Stock vs. 2oo3 lighting</title><style>{STYLES}</style></head><body>",
        '<header id="top"><div class="wrap"><h1>Stock vs. 2oo3 lighting</h1>',
        f"<p>{scene_count} matched views across {map_count} maps. Select either image to open its {width} × {height} PNG.</p>",
        f'<nav class="toplinks" aria-label="Campaigns">{links}</nav></div></header><main class="wrap">',
    ]

    for campaign, (title, count) in CAMPAIGNS.items():
        blocks.append(f'<section class="campaign" id="{campaign}"><h2>{escape(title)}</h2>')
        sheet_links = " ".join(
            f'<a href="{escape(path, quote=True)}">Contact sheet {number}</a>'
            for number, path in enumerate(sheets[campaign], 1)
        )
        blocks.append(f'<nav class="sheets" aria-label="{escape(title)} contact sheets">{sheet_links}</nav>')
        map_names = [f"MAP{number:02}" for number in range(1, count + 1)]
        map_links = " ".join(f'<a href="#{campaign}-{name}">{name}</a>' for name in map_names)
        blocks.append(f'<nav class="maplinks" aria-label="{escape(title)} maps">{map_links}</nav>')
        for map_name in map_names:
            map_id = f"{campaign}-{map_name}"
            map_scenes = [row for row in scenes if row["campaign"] == campaign and row["map"] == map_name]
            map_title = map_scenes[0]["map_title"]
            heading = f"{map_name} · {escape(map_title)}" if map_title else map_name
            blocks.append(
                f'<section class="map" id="{map_id}"><h3><a href="#{map_id}">{heading}</a>'
                f'<a class="up" href="#{campaign}">Maps</a></h3>'
            )
            for scene in map_scenes:
                label = escape(scene["label"])
                scene_id = f"{map_id}-{scene['number']:02}"
                info = "<p>2oo3 flashlight on</p>" if scene["flashlight"] else ""
                blocks.append(
                    f'<article class="scene" id="{scene_id}"><div class="scene-heading"><h4>{label}</h4>{info}</div>'
                    '<div class="pair">'
                )
                for variant, variant_title in VARIANTS.items():
                    image = escape(scene["frames"][variant]["path"], quote=True)
                    blocks.append(
                        f'<figure><a href="{image}"><img src="{image}" width="{width}" height="{height}" '
                        f'loading="lazy" decoding="async" alt="{escape(title)} {map_name}, {label}, {variant_title}"></a>'
                        f'<figcaption><a href="{image}">{variant_title}<span>Open PNG</span></a></figcaption></figure>'
                    )
                blocks.append("</div></article>")
            blocks.append("</section>")
        blocks.append("</section>")

    blocks.append(
        '</main><footer class="wrap"><a href="setup/provenance.txt">Builds and capture setup</a> · '
        '<a href="setup/qa.json">Capture verification and image differences</a>'
        '</footer></body></html>'
    )
    (root / "index.html").write_text("\n".join(blocks) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Capture directory")
    parser.add_argument("--scenes", type=Path, help="Scene manifest, default setup/selected-scenes.json")
    parser.add_argument("--size", nargs=2, type=int, metavar=("WIDTH", "HEIGHT"),
                        help="Required screenshot size, defaults to matching all images")
    args = parser.parse_args()
    root = args.root.resolve()
    setup = root / "setup"
    setup.mkdir(parents=True, exist_ok=True)
    report_path = setup / "qa.json"
    try:
        scenes = list(read_scenes(args.scenes or setup / "selected-scenes.json"))
    except (OSError, TypeError, ValueError, KeyError, AttributeError) as error:
        report_path.write_text(json.dumps({"errors": [str(error)]}, indent=2) + "\n", encoding="utf-8")
        parser.exit(1, f"{error}\nSee {report_path}\n")

    report = verify_frames(root, scenes, tuple(args.size) if args.size else None)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if report["errors"]:
        parser.exit(1, f"Found {len(report['errors'])} capture errors. See {report_path}\n")

    sheets = make_contact_sheets(root, scenes, report["size"])
    make_gallery(root, scenes, report, sheets)
    print(f"Decoded {report['decoded_frame_count']} PNGs for {len(scenes)} pairs, "
          f"with {len(report['warnings'])} warnings. Open {root / 'index.html'}.")


if __name__ == "__main__":
    main()
