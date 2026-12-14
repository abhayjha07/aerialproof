import io

from PIL import ExifTags, Image

from engine.forensics.metadata import display_exif


def test_private_tags_are_present_but_not_displayed():
    with Image.new("RGB", (8, 8)) as image:
        assert display_exif(image) == ({}, "absent")
        image.getexif()[315] = "private artist"
        assert display_exif(image) == ({}, "present")


def test_nested_fields_without_gps_offsets_or_coordinates():
    raw = io.BytesIO()
    with Image.new("RGB", (8, 8)) as image:
        tags = image.getexif()
        tags[ExifTags.IFD.Exif] = {36867: "2026:04:12 09:10:11"}
        tags[ExifTags.IFD.GPSInfo] = {1: "N", 2: (10, 20, 30)}
        image.save(raw, "JPEG", exif=tags)
    with Image.open(raw) as decoded:
        fields, status = display_exif(decoded)
    assert status == "present"
    assert fields == {
        "DateTimeOriginal": "2026:04:12 09:10:11",
        "GPSInfo": "GPS directory referenced (coordinates withheld)",
    }
