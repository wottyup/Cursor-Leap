import io
import unittest
from PIL import Image
from screenshot_codec import save_dib_png


class ScreenshotCodecTest(unittest.TestCase):
    def test_rgb_pixels_and_row_padding_survive_clipboard_conversion(self):
        for width in (1, 2, 3, 4, 17, 580):
            with self.subTest(width=width):
                original = Image.new('RGB', (width, 7))
                original.putdata([((i * 19) % 256, (i * 71) % 256, (i * 137) % 256)
                                  for i in range(width * 7)])
                bmp = io.BytesIO()
                original.save(bmp, format='BMP')
                png = io.BytesIO()
                save_dib_png(bmp.getvalue()[14:], png)
                png.seek(0)
                with Image.open(png) as decoded:
                    self.assertEqual(original.size, decoded.size)
                    self.assertEqual(original.tobytes(), decoded.convert('RGB').tobytes())


if __name__ == '__main__':
    unittest.main()
