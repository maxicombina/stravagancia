"""garage-054 B5 (ENT-02): what one photo upload costs, and when it is paid.

1. Order. Without photo storage (garage-010 has no bucket yet), or with broken quota settings, an upload is
   refused before the image is read or decoded.
2. Memory. `process_photo` shrinks a large photo before it orients and converts it, so no full-size copy is
   made. The peak is measured in a fresh process with VmHWM (Linux), not with ru_maxrss: a child started by
   subprocess inherits through exec the peak of this pytest process, which hides the growth.
3. The output does not change: the same dimensions for any photo, orientation, and a soft alpha edge.

Only synthetic images, generated here.
"""
from io import BytesIO
import json
from pathlib import Path
import struct
import subprocess
import sys
from unittest.mock import patch
import zlib

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse
from PIL import Image, ImageChops, ImageDraw, ImageStat
import pytest

from . import photos as processing
from .models import Bike, Photo, PhotoStorageObject
from .services import photos
from .services.ownership import InventoryNotFound, create_inventory
from .tests_photos_domain import MemoryPhotoStorage, image_bytes, inventory  # noqa: F401 (pytest fixture)

ROOT = Path(__file__).resolve().parent.parent
STORAGE_UNAVAILABLE = "El almacenamiento de fotos no está disponible."
ORIENTATION = 274
COLOURS = [(230, 20, 20), (20, 230, 20), (20, 20, 230), (230, 230, 20)]
# Where each source quadrant (top-left, top-right, bottom-left, bottom-right) ends up, per EXIF orientation.
QUADRANT_ORDER = {1: [0, 1, 2, 3], 2: [1, 0, 3, 2], 3: [3, 2, 1, 0], 4: [2, 3, 0, 1],
                  5: [0, 2, 1, 3], 6: [2, 0, 3, 1], 7: [3, 1, 2, 0], 8: [1, 3, 0, 2]}


def encoded(image, format, **options):
    output = BytesIO()
    image.save(output, format=format, **options)
    return output.getvalue()


def exif_with(orientation):
    exif = Image.Exif()
    exif[ORIENTATION] = orientation
    return exif


def quadrant_image(size):
    width, height = size
    image = Image.new("RGB", size)
    for colour, box in zip(COLOURS, [(0, 0, width // 2, height // 2), (width // 2, 0, width, height // 2),
                                     (0, height // 2, width // 2, height), (width // 2, height // 2, width, height)]):
        image.paste(colour, box)
    return image


def quadrant_jpeg(size, orientation):
    with quadrant_image(size) as image:
        return encoded(image, "JPEG", quality=95, subsampling=0, exif=exif_with(orientation))


def assert_quadrants(result, orientation):
    with Image.open(BytesIO(result.data)) as output, output.convert("RGB") as rgb:
        width, height = rgb.size
        observed = [rgb.getpixel(point) for point in [(width // 4, height // 4), (3 * width // 4, height // 4),
                                                      (width // 4, 3 * height // 4), (3 * width // 4, 3 * height // 4)]]
    for colour, index in zip(observed, QUADRANT_ORDER[orientation]):
        assert all(abs(a - b) < 20 for a, b in zip(colour, COLOURS[index])), (orientation, observed)


class ForbiddenStream:
    """An upload that must not be read: any read means the photo was processed."""
    def read(self, size=-1):
        raise AssertionError("the photo was read although it cannot be stored")


@pytest.fixture
def no_storage(monkeypatch):
    for name in ("ENDPOINT_URL", "REGION", "BUCKET", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY"):
        monkeypatch.delenv("GARAGE_S3_" + name, raising=False)


# 1. Order: storage and quota settings are checked before the photo is touched.

@pytest.mark.django_db(transaction=True)  # upload_photo refuses to run inside a test transaction
def test_without_storage_the_upload_is_refused_before_decoding_the_image(inventory, no_storage):
    owner, _, bike, _ = inventory
    client = Client()
    client.force_login(owner)
    with patch("garage.services.photos.process_photo", wraps=processing.process_photo) as decoder:
        response = client.post(reverse("garage:bike-photo-create", args=[bike.pk]),
                               {"photo": SimpleUploadedFile("a.png", image_bytes(), content_type="image/png")})
    assert response.status_code == 200
    assert STORAGE_UNAVAILABLE in response.content.decode()
    assert not Photo.objects.exists() and not PhotoStorageObject.objects.exists()
    assert decoder.call_count == 0, f"process_photo ran {decoder.call_count} time(s) although there is no storage"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("source", [ForbiddenStream(), b"not a photo"], ids=["unread", "broken-photo"])
def test_without_storage_the_photo_is_not_read_and_even_a_broken_one_gets_the_storage_message(inventory, no_storage, source):
    owner, _, bike, _ = inventory
    with pytest.raises(ValidationError) as error:
        photos.upload_photo(owner, target_model=Bike, target_id=bike.pk, source=source)
    assert error.value.code == "photo_storage_unavailable" and error.value.messages == [STORAGE_UNAVAILABLE]
    assert not Photo.objects.exists() and not PhotoStorageObject.objects.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("setting", ["GARAGE_PHOTO_OWNER_QUOTA_BYTES", "GARAGE_PHOTO_PROJECT_QUOTA_BYTES"])
@pytest.mark.parametrize("value", [0, "not-a-number", 4_000_000_001])
def test_invalid_quota_config_refuses_before_decoding(inventory, setting, value):
    owner, _, bike, _ = inventory
    backend = MemoryPhotoStorage()
    with override_settings(**{setting: value}), \
            patch.object(photos, "process_photo", side_effect=AssertionError("decoded with broken quotas")):
        with pytest.raises(ValidationError) as error:
            photos.upload_photo(owner, target_model=Bike, target_id=bike.pk, source=ForbiddenStream(), storage=backend)
    assert error.value.code == "photo_storage_unavailable" and error.value.messages == [STORAGE_UNAVAILABLE]
    assert not backend.calls and not Photo.objects.exists() and not PhotoStorageObject.objects.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("broken", ["no-storage", "bad-quota"])
@pytest.mark.parametrize("replacing", [False, True], ids=["new", "foreign-replacement"])
def test_a_foreign_destination_is_still_not_found_before_the_storage_check(inventory, no_storage, broken, replacing):
    owner, other, bike, _ = inventory
    foreign_bike = create_inventory(other, Bike, name="Synthetic foreign bike")
    foreign_photo = photos.upload_photo(other, target_model=Bike, target_id=foreign_bike.pk, source=image_bytes(),
                                        storage=MemoryPhotoStorage())
    target, replace_id = (bike, foreign_photo.pk) if replacing else (foreign_bike, None)
    settings = {"GARAGE_PHOTO_OWNER_QUOTA_BYTES": 0} if broken == "bad-quota" else {}
    with override_settings(**settings), patch.object(photos, "process_photo", side_effect=AssertionError("decoded")):
        with pytest.raises(InventoryNotFound):
            photos.upload_photo(owner, target_model=Bike, target_id=target.pk, source=ForbiddenStream(),
                                replace_id=replace_id, storage=MemoryPhotoStorage() if broken == "bad-quota" else None)
    assert Photo.objects.count() == PhotoStorageObject.objects.count() == 1


# 2. Memory: the peak of one accepted photo, in a fresh process.

MEASURE = """
import json, sys
sys.path.insert(0, sys.argv[1])
from garage.photos import process_photo

def peak_kb():
    with open('/proc/self/status') as status:
        for line in status:
            if line.startswith('VmHWM:'):
                return int(line.split()[1])

with open(sys.argv[2], 'rb') as source:
    data = source.read()
before = peak_kb()
result = process_photo(data)
after = peak_kb()
print(json.dumps({'grown_mb': (after - before) / 1024, 'size': [result.width, result.height]}))
"""


def write_synthetic(path, mode, size, format):
    colour = {"RGB": (10, 20, 30), "RGBA": (10, 20, 30, 128)}.get(mode, 0)
    with Image.new(mode, size, colour) as image:
        options = {}
        if mode == "P":
            image.putpalette([0, 0, 0, 200, 100, 50] + [0] * (768 - 6))
            image.paste(1, (size[0] // 2, 0, size[0], size[1]))
            options["transparency"] = 0
        image.save(path, format, **options)


@pytest.mark.skipif(not Path("/proc/self/status").exists(), reason="VmHWM is read from Linux /proc")
# Growth before the change, in MB: 318, 174, 341, 219, 437, 418 and 294. After it: 52, 82, 150, 128, 246, 296
# and 294. Keeping the full-size pixels alive after the reduction costs 114 on the 12 MP JPEG, over its budget.
@pytest.mark.parametrize("mode,size,format,expected,budget_mb", [
    ("RGB", (6000, 4000), "JPEG", (2000, 1333), 100),
    ("RGB", (4000, 3000), "JPEG", (2000, 1500), 100),
    ("RGB", (5000, 5000), "PNG", (2000, 2000), 220),
    ("RGBA", (4000, 3000), "PNG", (2000, 1500), 170),
    ("RGBA", (5000, 5000), "PNG", (2000, 2000), 320),
    ("RGBA", (4000, 4000), "WEBP", (2000, 2000), 360),
    ("P", (5000, 5000), "PNG", (2000, 2000), 330),  # Guard: palettes keep today's order (soft alpha).
], ids=["jpeg-24mp", "jpeg-12mp", "png-rgb-25mp", "png-rgba-12mp", "png-rgba-25mp", "webp-rgba-16mp", "png-palette-25mp"])
def test_one_photo_stays_under_its_memory_budget(tmp_path, mode, size, format, expected, budget_mb):
    source = tmp_path / "synthetic.bin"
    write_synthetic(source, mode, size, format)
    done = subprocess.run([sys.executable, "-I", "-c", MEASURE, str(ROOT), str(source)],
                          capture_output=True, text=True, timeout=120, check=True)
    measure = json.loads(done.stdout.strip().splitlines()[-1])
    assert tuple(measure["size"]) == expected  # Accepted: there is no new pixel cap (D5.3).
    assert measure["grown_mb"] <= budget_mb, (f"{format} {mode} {size}: {source.stat().st_size:,} bytes "
                                              f"raised the peak by {measure['grown_mb']:.0f} MB")


# 3. The output is today's.

@pytest.mark.parametrize("orientation,expected", [(3, (2000, 1333)), (5, (1333, 2000)), (6, (1333, 2000)),
                                                  (8, (1333, 2000))])
def test_a_rotated_24_mp_jpeg_keeps_orientation_and_size(orientation, expected):
    result = processing.process_photo(quadrant_jpeg((6000, 4000), orientation))
    assert (result.width, result.height) == expected
    assert_quadrants(result, orientation)


@pytest.mark.parametrize("mode,format,size,orientation,expected", [
    ("RGB", "JPEG", (4000, 2667), 6, (1333, 2000)),
    ("RGB", "JPEG", (4000, 3001), 6, (1500, 2000)),
    ("RGB", "JPEG", (4001, 4000), 1, (2000, 2000)),
    ("RGB", "JPEG", (4000, 2667), 1, (2000, 1334)),
    ("RGB", "JPEG", (6001, 4000), 1, (2000, 1333)),
    ("RGB", "JPEG", (6200, 4000), 6, (1290, 2000)),
    ("RGB", "JPEG", (5000, 4999), 6, (2000, 2000)),
    ("RGB", "JPEG", (2001, 1), 8, (1, 2000)),
    ("L", "JPEG", (4000, 2667), 6, (1333, 2000)),
    ("CMYK", "JPEG", (4000, 3001), 6, (1500, 2000)),
    ("L", "PNG", (4001, 4000), 1, (2000, 2000)),
    ("LA", "PNG", (4000, 2667), 6, (1333, 2000)),
    ("RGBA", "PNG", (4000, 3001), 6, (1500, 2000)),
    ("RGB", "PNG", (6000, 600), 1, (2000, 200)),
    ("RGB", "PNG", (1, 4001), 1, (1, 2000)),
    ("RGB", "PNG", (2000, 2000), 6, (2000, 2000)),
    ("P", "PNG", (4001, 4000), 1, (2000, 2000)),
    ("RGBA", "WEBP", (4001, 4000), 1, (2000, 2000)),
    ("RGB", "WEBP", (4000, 2667), 6, (1333, 2000)),
])
def test_output_size_is_todays(mode, format, size, orientation, expected):
    colour = {"L": 100, "LA": (100, 128), "CMYK": (10, 20, 30, 40), "RGBA": (10, 20, 30, 128), "P": 3}.get(mode, (90, 120, 150))
    with Image.new(mode, size, colour) as image:
        result = processing.process_photo(encoded(image, format, exif=exif_with(orientation)))
    assert (result.width, result.height) == expected


@pytest.mark.parametrize("orientation", range(1, 9))
def test_output_size_is_todays_in_every_orientation(orientation):
    """4000 x 2667 is a size where fitting before or after turning gives different results (1333 or 1334)."""
    with Image.new("RGB", (4000, 2667), (90, 120, 150)) as image:
        result = processing.process_photo(encoded(image, "JPEG", exif=exif_with(orientation)))
    assert (result.width, result.height) == ((2000, 1334) if orientation <= 4 else (1333, 2000))


XMP_ORIENTATION_6 = (
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    b'<rdf:Description xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="6"/></rdf:RDF></x:xmpmeta>')


def png_chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def png_oriented_after_its_pixels(image, late, early_orientation=None):
    """A PNG with an eXIf chunk before its pixels (IDAT) and orientation 6 only after them.

    The early chunk has no orientation, or `early_orientation`. The late one is an XMP iTXt chunk or a second
    eXIf chunk. Pillow reads the chunks after IDAT only when it loads the pixels.
    """
    early = Image.Exif()
    early[271] = "Synthetic"  # Make: the early chunk exists but says nothing about orientation.
    if early_orientation:
        early[ORIENTATION] = early_orientation
    data = encoded(image, "PNG", exif=early)
    end = data.rindex(b"IEND") - 4
    if late == "xmp":
        trailer = png_chunk(b"iTXt", b"XML:com.adobe.xmp\x00\x00\x00\x00\x00" + XMP_ORIENTATION_6)
    else:
        trailer = png_chunk(b"eXIf", exif_with(6).tobytes().removeprefix(b"Exif\x00\x00"))
    return data[:end] + trailer + data[end:]


@pytest.mark.parametrize("mode,size,late,early_orientation,expected", [
    ("RGB", (4000, 2667), "xmp", None, (1333, 2000)),
    ("RGB", (4000, 3001), "exif", None, (1500, 2000)),
    ("RGB", (80, 60), "xmp", None, (60, 80)),
    ("RGB", (80, 60), "exif", 3, (60, 80)),
    ("P", (4000, 2667), "exif", None, (1333, 2000)),
    ("P", (80, 60), "xmp", None, (60, 80)),
], ids=["shrunk-xmp", "shrunk-exif", "small-xmp", "small-later-exif-wins", "palette-exif", "small-palette-xmp"])
def test_a_png_oriented_after_its_pixels_is_oriented_and_sized_as_today(mode, size, late, early_orientation,
                                                                        expected):
    """The orientation is the one exif_transpose finds once the pixels are loaded, whichever path the photo takes."""
    with quadrant_image(size) as rgb, (rgb.quantize(4) if mode == "P" else rgb.copy()) as image:
        source = png_oriented_after_its_pixels(image, late, early_orientation)
    result = processing.process_photo(source)
    assert (result.width, result.height) == expected
    assert_quadrants(result, 6)


def fitted_sizes_sample():
    sizes = {(2000, 2000), (2001, 2000), (2000, 2001), (1990, 1990), (2000, 1), (2001, 1), (1, 2001), (6200, 1)}
    for width in range(1990, 6201, 61):
        for height in {width * 2 // 3, width * 2 // 3 + 1, width * 3 // 4, width * 3 // 4 + 1, width * 9 // 16,
                       width - 1, width, width + 1, width // 6, 1}:
            sizes |= {(width, height), (height, width)}
    return sorted(sizes)


def test_fitted_size_follows_pillow():
    differences = []
    for width, height in fitted_sizes_sample():
        with Image.new("1", (width, height)) as image:  # Mode "1" resizes with NEAREST: cheap.
            image.thumbnail((processing.MAX_LONG_EDGE, processing.MAX_LONG_EDGE))
            if processing._fitted_size(width, height) != image.size:
                differences.append(((width, height), processing._fitted_size(width, height), image.size))
    assert not differences, differences[:5]


@pytest.mark.parametrize("orientation", range(1, 9))
def test_every_orientation_of_a_large_photo_by_quadrant(orientation):
    result = processing.process_photo(quadrant_jpeg((2400, 1601), orientation))
    assert (result.width, result.height) == ((2000, 1334) if orientation <= 4 else (1334, 2000))
    assert_quadrants(result, orientation)


@pytest.mark.parametrize("mode,transparent,opaque", [("RGB", (0, 0, 0), (200, 100, 50)), ("L", 0, 200)])
def test_rgb_and_grey_png_with_a_transparent_colour_keep_smooth_alpha(mode, transparent, opaque):
    with Image.new(mode, (4000, 40), transparent) as image:
        image.paste(opaque, (2001, 0, 4000, 40))
        source = encoded(image, "PNG", transparency=transparent)
    result = processing.process_photo(source)
    assert (result.width, result.height) == (2000, 20)
    with Image.open(BytesIO(result.data)) as output:
        assert output.mode == "RGBA"
        assert output.getpixel((100, 10))[3] == 0 and output.getpixel((1900, 10))[3] == 255
        edge = [output.getpixel((x, 10)) for x in range(990, 1010)]
    assert any(0 < pixel[3] < 255 for pixel in edge), edge
    assert not [pixel for pixel in edge if pixel[3] == 255 and pixel[0] < 150], edge


@pytest.mark.parametrize("size,edge", [((4001, 4001), 3900), ((5001, 4001), 4900)])
def test_a_reduced_jpeg_keeps_its_edges_where_they_were(size, edge):
    """A JPEG decoded at half size is mapped back onto the whole original: a sharp edge does not move."""
    width, height = size
    with Image.new("L", size, 0) as image:
        image.paste(255, (edge, 0, width, height))
        result = processing.process_photo(encoded(image, "JPEG", quality=100))
    position = edge * result.width / width
    column = int(position)
    with Image.open(BytesIO(result.data)) as output, output.convert("L") as grey:
        left, straddling, right = (grey.getpixel((x, result.height // 2)) for x in (column - 1, column, column + 1))
    assert left < 40 and right > 215, (left, straddling, right)
    assert abs(straddling - 255 * (1 - (position - column))) < 40, (left, straddling, right)


def thin_lines(size):
    image = Image.new("L", size, 0)
    draw = ImageDraw.Draw(image)
    for x in range(0, size[0], 30):
        draw.rectangle((x, 0, x + 2, size[1]), fill=255)  # 3 px wide here, about 1 px in the output.
    return image


@pytest.mark.parametrize("size", [(6000, 4000), (4000, 4000)])
def test_a_drafted_jpeg_keeps_todays_detail(size):
    """A JPEG decoded at a reduced scale never goes below the output size, so fine detail is not lost.

    Today's output decodes every pixel and shrinks with Image.thumbnail. Measured mean difference: 3.1 and 1.2;
    decoding at 1/4 and enlarging back to 2000 px gives 15.9 and 19.4.
    """
    with thin_lines(size) as image:
        source = encoded(image, "JPEG", quality=95)
    result = processing.process_photo(source)
    with Image.open(BytesIO(source)) as today, Image.open(BytesIO(result.data)) as output, \
            output.convert("L") as grey:
        today.load()  # Every pixel: loaded first, thumbnail cannot draft.
        today.thumbnail((processing.MAX_LONG_EDGE, processing.MAX_LONG_EDGE), Image.Resampling.LANCZOS)
        assert grey.size == today.size
        assert ImageStat.Stat(ImageChops.difference(grey, today)).mean[0] < 8


def transparent_colour_png(mode, size):
    transparent = (0, 0, 0) if mode == "RGB" else 0
    with Image.new(mode, size, transparent) as image:
        return encoded(image, "PNG", transparency=transparent)


def palette_png(size, **options):
    with Image.new("P", size, 1) as image:
        image.putpalette([0, 0, 0, 200, 100, 50] + [0] * (768 - 6))
        return encoded(image, "PNG", **options)


def plain(mode, format, size):
    colour = {"RGB": (90, 120, 150), "RGBA": (90, 120, 150, 128), "LA": (100, 128), "CMYK": (10, 20, 30, 40)}.get(mode, 1)
    with Image.new(mode, size, colour) as image:
        return encoded(image, format)


@pytest.mark.parametrize("source,shrinks_first", [
    (lambda size: plain("RGB", "JPEG", size), True),
    (lambda size: plain("CMYK", "JPEG", size), True),
    (lambda size: plain("L", "JPEG", size), True),
    (lambda size: plain("RGBA", "PNG", size), True),
    (lambda size: plain("LA", "PNG", size), True),
    (lambda size: plain("RGB", "WEBP", size), True),
    (lambda size: palette_png(size), False),
    (lambda size: palette_png(size, transparency=0), False),
    (lambda size: transparent_colour_png("RGB", size), False),
    (lambda size: transparent_colour_png("L", size), False),
    (lambda size: plain("1", "PNG", size), False),
], ids=["jpeg-rgb", "jpeg-cmyk", "jpeg-grey", "png-rgba", "png-grey-alpha", "webp-rgb", "png-palette",
        "png-palette-transparent", "png-rgb-transparent-colour", "png-grey-transparent-colour", "png-bilevel"])
def test_only_modes_that_keep_the_result_shrink_before_they_are_oriented(source, shrinks_first):
    """D5.2: RGB, RGBA, L, LA and CMYK without a transparent colour shrink first; the rest keep today's order."""
    oriented = []
    def spy(image, **options):
        oriented.append(image.size)
        return original(image, **options)
    original = processing.ImageOps.exif_transpose
    with patch.object(processing.ImageOps, "exif_transpose", spy):
        result = processing.process_photo(source((2400, 1601)))
    assert (result.width, result.height) == (2000, 1334)
    assert oriented == [(2000, 1334) if shrinks_first else (2400, 1601)]


def test_a_large_opaque_palette_is_still_smoothed():
    """Palettes resize with NEAREST in Pillow: they keep converting first, so a hard edge still blends."""
    with Image.new("P", (4000, 40), 0) as image:
        image.putpalette([0, 0, 0, 200, 100, 50] + [0] * (768 - 6))
        image.paste(1, (2001, 0, 4000, 40))
        result = processing.process_photo(encoded(image, "PNG"))
    assert (result.width, result.height) == (2000, 20)
    with Image.open(BytesIO(result.data)) as output:
        assert output.mode == "RGB"
        edge = [output.getpixel((x, 10))[0] for x in range(990, 1010)]
    assert any(40 < red < 160 for red in edge), edge
