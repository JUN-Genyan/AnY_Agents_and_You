"""Sync the AnY T2 identity and build app icons if the packaged kit is absent."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
WEBSITE_ASSETS = ROOT / "website" / "assets"
T2_KIT = ROOT / "design" / "brand" / "any-logo-t2"

INK = "#141413"
PAPER = "#FAF9F5"
DARK_PAPER = "#EFECE6"
SIZE = 1024

MARK_PATH = "M8 11H15L24 29H40L49 11H56L35 55H29Z M27 35H37L32 46Z"
OUTER_POLY = [(8, 11), (15, 11), (24, 29), (40, 29), (49, 11), (56, 11), (35, 55), (29, 55)]
INNER_POLY = [(27, 35), (37, 35), (32, 46)]


def svg(app_icon: bool = False, mono: bool = False, dark: bool = False) -> str:
    """Build an SVG string for the sharp ∀ mark."""
    if app_icon:
        bg = f'<rect width="64" height="64" rx="14" fill="{INK}"/>'
        body = f'<g transform="translate(8 8) scale(.75)"><path fill-rule="evenodd" d="{MARK_PATH}" fill="{PAPER}"/></g>'
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><title>AnY</title>{bg}{body}</svg>\n'
    fill = "currentColor" if mono else (DARK_PAPER if dark else INK)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<title>AnY</title><path fill-rule="evenodd" d="{MARK_PATH}" fill="{fill}"/>'
        "</svg>\n"
    )


def render_app_icon() -> Image.Image:
    """Render the supersampled 1024x1024 rounded app icon matching logo-app.svg."""
    im = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    radius = SIZE * (14 / 64)
    draw.rounded_rectangle((0, 0, SIZE - 1, SIZE - 1), radius, fill=INK)

    mask = Image.new("L", (SIZE, SIZE), 0)
    mask_draw = ImageDraw.Draw(mask)
    scale = 0.75 * (SIZE / 64)
    offset = 8 * (SIZE / 64)
    outer_pts = [(offset + x * scale, offset + y * scale) for x, y in OUTER_POLY]
    inner_pts = [(offset + x * scale, offset + y * scale) for x, y in INNER_POLY]
    mask_draw.polygon(outer_pts, fill=255)
    mask_draw.polygon(inner_pts, fill=0)

    fg = Image.new("RGBA", (SIZE, SIZE), PAPER)
    im.paste(fg, (0, 0), mask)
    return im


def main() -> None:
    STATIC.mkdir(exist_ok=True)
    WEBSITE_ASSETS.mkdir(parents=True, exist_ok=True)

    t2_master = T2_KIT / "any-logo-master.svg"
    t2_emblem = T2_KIT / "any-logo-transparent.svg"
    t2_ico = T2_KIT / "icon.ico"
    t2_icns = T2_KIT / "icon.icns"
    t2_192 = T2_KIT / "png" / "any-logo-192.png"
    t2_512 = T2_KIT / "png" / "any-logo-512.png"
    if all(p.is_file() for p in (t2_master, t2_ico, t2_icns, t2_192, t2_512)):
        master_bytes = t2_master.read_bytes()
        (STATIC / "logo-collaboration.svg").write_bytes(master_bytes)
        (STATIC / "logo-app.svg").write_bytes(master_bytes)
        # Match the checked-in aliases without carrying whitespace from the SVG masters.
        master = "\n".join(line.rstrip() for line in t2_master.read_text(encoding="utf-8").splitlines()) + "\n"
        for target in (STATIC / "logo.svg", STATIC / "logo-dark.svg", WEBSITE_ASSETS / "logo.svg"):
            target.write_text(master, encoding="utf-8", newline="\n")
        if t2_emblem.is_file():
            emblem = "\n".join(line.rstrip() for line in t2_emblem.read_text(encoding="utf-8").splitlines()) + "\n"
            (WEBSITE_ASSETS / "t2-emblem.svg").write_text(emblem, encoding="utf-8", newline="\n")
        ico_bytes = t2_ico.read_bytes()
        (ROOT / "roundtable.ico").write_bytes(ico_bytes)
        icns_bytes = t2_icns.read_bytes()
        (ROOT / "roundtable.icns").write_bytes(icns_bytes)
        (ROOT / "roundtable_preview.png").write_bytes(t2_512.read_bytes())
        png192_bytes = t2_192.read_bytes()
        (STATIC / "icon-192.png").write_bytes(png192_bytes)
        (WEBSITE_ASSETS / "icon-192.png").write_bytes(png192_bytes)
        print("Synced AnY T2 logo SVG, Windows ICO, macOS ICNS, and web icon assets.")
        return

    for name, content in (
        ("logo.svg", svg()),
        ("logo-app.svg", svg(app_icon=True)),
        ("logo-dark.svg", svg(dark=True)),
        ("logo-mono.svg", svg(mono=True)),
    ):
        (STATIC / name).write_text(content, encoding="utf-8")

    im = render_app_icon()
    ico_sizes = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
    ico_source = im.resize((256, 256), Image.Resampling.LANCZOS)
    ico_source.save(ROOT / "roundtable.ico", sizes=ico_sizes)

    im.save(ROOT / "roundtable.icns", format="ICNS")

    im.resize((512, 512), Image.Resampling.LANCZOS).save(ROOT / "roundtable_preview.png")
    icon_192 = im.resize((192, 192), Image.Resampling.LANCZOS)
    icon_192.save(STATIC / "icon-192.png")
    (WEBSITE_ASSETS / "icon-192.png").write_bytes((STATIC / "icon-192.png").read_bytes())
    print("Generated AnY ∀ SVG, Windows ICO, macOS ICNS, and web icon assets.")


if __name__ == "__main__":
    main()
