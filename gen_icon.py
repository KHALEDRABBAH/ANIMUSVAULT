from PIL import Image
from pathlib import Path

source = Image.open('assets/branding/animusvault-emblem.png').convert('RGBA')
icons_dir = Path('browser_extension/icons')
icons_dir.mkdir(parents=True, exist_ok=True)
for size in (16, 32, 48, 128):
    icon = source.resize((size, size), Image.Resampling.LANCZOS)
    icon.save(icons_dir / f'icon{size}.png', optimize=True)
