"""Save sized copies of each national park's photo in statics/photos.

nps.gov takes many seconds to resize a photo nobody has asked for recently, so
the main parks' photos are served from this site. Only photos credited to NPS
are used. Run again to refresh:  NPS_API_KEY=... python tools/fetch_photos.py
Needs Pillow, which the website itself doesn't.
"""
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402

OUT = app.PHOTO_DIR
SIZES = {"thumb": 160, "card": 720, "hero": 1500}


def save(park):
    photo = app._photo(park["images"])
    if not photo:
        return None
    resp = requests.get(photo["url"], timeout=40)
    resp.raise_for_status()
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(resp.content))).convert("RGB")
    for name, width in SIZES.items():
        copy = image.copy()
        copy.thumbnail((width, width))
        copy.save(OUT / f"{park['parkCode']}-{name}.webp", quality=70, method=6)
    return park["parkCode"], photo


def main():
    OUT.mkdir(exist_ok=True)
    raw = [p for p in app.nps_get_all("parks") if app.is_national_park(app.normalize_park(p))]
    with ThreadPoolExecutor(4) as pool:
        saved = dict(filter(None, pool.map(save, raw)))
    (OUT / "photos.json").write_text(json.dumps(saved, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    print(f"{len(saved)} of {len(raw)} parks saved")


if __name__ == "__main__":
    main()
