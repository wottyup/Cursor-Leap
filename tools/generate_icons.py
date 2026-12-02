"""Generate platform icons from the project's single SVG logo source."""
import argparse
import io
from pathlib import Path

try:
    import resvg_py
    from PIL import Image
except ImportError as error:
    raise SystemExit(
        '请先安装图标构建依赖：python -m pip install -r tools/requirements-icons.txt'
    ) from error


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'image_20261027_213414-imagetracerjs-v0.7.1-compact-contour-on.svg'
OUTPUT = ROOT / 'build' / 'generated-icons'
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
ANDROID_SIZES = {'mdpi': 48, 'hdpi': 72, 'xhdpi': 96, 'xxhdpi': 144, 'xxxhdpi': 192}


def square_icon(logo, size, occupancy=0.8):
    # Android keeps space for circular masks; Windows uses its previous icon scale.
    image = logo.copy()
    image.thumbnail((round(size * occupancy), round(size * occupancy)), Image.Resampling.LANCZOS)
    square = Image.new('RGBA', (size, size))
    square.alpha_composite(image, ((size - image.width) // 2, (size - image.height) // 2))
    return square


def save_icon(image, path, **options):
    content = io.BytesIO()
    image.save(content, **options)
    data = content.getvalue()
    # Avoid rebuilding platform resources if the source and rendering are unchanged.
    if path.is_file() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def generate(platform):
    data = resvg_py.svg_to_bytes(svg_path=str(SOURCE), width=1536, skip_system_fonts=True)
    with Image.open(io.BytesIO(data)) as rendered:
        logo = rendered.convert('RGBA')
    bounds = logo.getchannel('A').getbbox()
    if bounds is None:
        raise ValueError('Logo SVG 没有可见内容')
    logo = logo.crop(bounds)

    if platform in ('all', 'windows'):
        save_icon(logo, OUTPUT / 'windows' / 'logo.png', format='PNG')
        save_icon(square_icon(logo, 256, occupancy=0.94), OUTPUT / 'windows' / 'logo.ico',
                  format='ICO', sizes=[(size, size) for size in ICO_SIZES])
    if platform in ('all', 'android'):
        for density, size in ANDROID_SIZES.items():
            save_icon(square_icon(logo, size),
                      OUTPUT / 'android' / ('mipmap-' + density) / 'ic_launcher.png', format='PNG')
    print('Logo: ' + SOURCE.name + ' -> build/generated-icons (' + platform + ')')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--platform', choices=('all', 'windows', 'android'), default='all')
    generate(parser.parse_args().platform)
