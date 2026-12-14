"""Display only selected EXIF fields, without treating IFD offsets as values."""

from typing import Literal

from PIL import ExifTags, Image

_FIELDS = frozenset({
    "Make", "Model", "DateTimeOriginal", "DateTime", "LensModel",
    "ISOSpeedRatings", "ExposureTime", "FNumber", "Orientation",
})


def display_exif(image: Image.Image) -> tuple[dict[str, str], Literal["present", "absent", "unreadable"]]:
    """Return tag presence separately from the privacy-filtered display fields."""
    try:
        tags = image.getexif()
        if not tags:
            return {}, "absent"
        fields = {}
        for directory in (tags, tags.get_ifd(ExifTags.IFD.Exif)):
            for tag, value in directory.items():
                name = ExifTags.TAGS.get(tag)
                if name in _FIELDS:
                    fields[name] = str(value)[:512]
        if ExifTags.IFD.GPSInfo in tags:
            fields["GPSInfo"] = "GPS directory referenced (coordinates withheld)"
        return fields, "present"
    except (OSError, ValueError, TypeError, IndexError, KeyError, SyntaxError, OverflowError):
        return {}, "unreadable"
