"""Decode Windows clipboard DIB data without inventing a BMP file header."""
import io
from PIL import Image


def save_dib_png(dib, path):
    # Pillow's DIB decoder calculates the pixel offset from the DIB header,
    # including masks/palettes. A BMP offset of 14 points at the header itself.
    with Image.open(io.BytesIO(dib)) as image:
        image.load()
        image.save(path, format='PNG')
