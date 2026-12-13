"""Make compact contact sheets from the current enhanced scouting run."""

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


setup = Path(__file__).resolve().parent
scenes = json.loads((setup / "scout-scenes.json").read_text(encoding="utf-8"))
font = ImageFont.load_default(size=14)

for game, maps in scenes.items():
    entries = list(maps.items())
    for offset in range(0, len(entries), 4):
        group = entries[offset:offset + 4]
        columns = max(len(spots) for _, spots in group)
        width, height = 304, 171
        cell_width, cell_height = 312, 198
        sheet = Image.new("RGB", (columns * cell_width, len(group) * cell_height), "#151820")
        labels = ImageDraw.Draw(sheet)
        enough = True
        for row, (map_name, spots) in enumerate(group):
            for index, spot in enumerate(spots):
                path = setup / "scout" / game / map_name / f"{index+1:02}-2oo3.png"
                if not path.exists():
                    enough = False
                    continue
                x, y = index * cell_width + 4, row * cell_height
                try:
                    with Image.open(path) as frame:
                        thumb = frame.resize((width, height), Image.Resampling.LANCZOS)
                except OSError:
                    enough = False
                    continue
                title = f"{map_name}  {index+1}   {spot['label']}"
                labels.text((x, y + 2), title[:45], font=font, fill="#f2f4f5")
                sheet.paste(thumb, (x, y + 21))
        if enough:
            sheet.save(setup / "scout" / f"{game}-{offset+1:02}.jpg", quality=87)
