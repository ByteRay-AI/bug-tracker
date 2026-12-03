"""Draw the link preview cards that WhatsApp, X, LinkedIn and Slack show.

Every advisory gets output/social/<slug>.png and every other page shares
output/social/site.png, which carries the same totals as the home page. The
templates point og:image at these files and scripts/verify_site.py checks them,
so a card that cannot be drawn stops the build.

Embargo: a card for an advisory under embargo is built from the vendor, the
product and the advisory ID only. Severity, CVE, state and the title never
reach the drawing code, matching the embargo rules in validate_advisories.py.

Fonts are the OFL copies in plugins/fonts/, because the site itself loads its
fonts from a CDN. Finished cards are kept in .cache/social-cards/, keyed by a
hash of everything that went into them, so a rebuild only redraws what changed.
A build with an empty cache, as in CI, draws the cards on all cores.
"""

from __future__ import annotations

import hashlib
import json
import logging
import multiprocessing
import os
import pickle
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from functools import cache, lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pelican import signals
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = Path(__file__).resolve().parent / "fonts"
LOGO = ROOT / "themes" / "argus" / "static" / "assets" / "argus-logo-monogram.png"
CACHE_DIR = ROOT / ".cache" / "social-cards"

# The size every platform accepts for a large preview, and a weight limit that
# keeps WhatsApp from dropping the image. verify_site.py enforces both.
WIDTH, HEIGHT = 1200, 630
MAX_BYTES = 300_000
# Cards are drawn at twice the size and scaled down, which smooths the shapes.
SCALE = 2

FONTS = {
    "display": "SpaceGrotesk-wght.ttf",
    "mono": "JetBrainsMono-wght.ttf",
}

# Colours from themes/argus/static/css/style.css.
PAPER = "#FFFFFF"
INK = "#0A1428"
INK_MUTE = "#5A627A"
INK_FAINT = "#9CA3AF"
CYAN = "#0891B2"
GOLD = "#B8860B"
LINE = (10, 20, 40, 26)
LINE_STRONG = (10, 20, 40, 46)
SEVERITY_COLOURS = {
    "critical": "#B42318",
    "high": "#B8860B",
    "medium": "#0891B2",
    "low": "#5A627A",
    "info": "#9CA3AF",
}

EDGE = 14
MARGIN = 72
FALLBACK_HOST = "pop.byteray.co.uk"
# Below this many cards to draw, starting worker processes costs more than it saves.
PARALLEL_FROM = 16


@cache
def load_font(name: str, size: int, weight: int) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONT_DIR / FONTS[name]), size * SCALE)
    font.set_variation_by_axes([weight])
    return font


@cache
def load_logo(height: int) -> Image.Image:
    """The monogram, cropped to its ink and scaled to the given height."""
    logo = Image.open(LOGO).convert("RGB")
    ink = logo.convert("L").point(lambda value: 255 if value < 245 else 0)
    # The artwork sits on an off-white ground, which would show as a faint box.
    logo = logo.crop(ink.getbbox()).point(lambda value: 255 if value >= 250 else value)
    width = round(logo.width * height / logo.height)
    return logo.resize((width * SCALE, height * SCALE), Image.Resampling.LANCZOS)


@lru_cache(maxsize=1)
def fingerprint() -> str:
    """Changes whenever this file, a font or the logo changes, which empties the cache."""
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for filename in sorted(FONTS.values()):
        digest.update((FONT_DIR / filename).read_bytes())
    digest.update(LOGO.read_bytes())
    return digest.hexdigest()


@lru_cache(maxsize=8192)
def text_length(text: str, font: ImageFont.FreeTypeFont) -> float:
    return font.getlength(text)


def tint(colour: str, alpha: int) -> tuple[int, int, int, int]:
    value = colour.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16), alpha)


class Canvas:
    """A card being drawn. Coordinates and sizes are in final 1200x630 pixels."""

    def __init__(self, background: str) -> None:
        self.image = Image.new("RGB", (WIDTH * SCALE, HEIGHT * SCALE), background)
        self.draw = ImageDraw.Draw(self.image, "RGBA")

    @staticmethod
    def measure(text: str, font: ImageFont.FreeTypeFont, tracking: float = 0.0) -> float:
        width = text_length(text, font) + tracking * font.size * max(len(text) - 1, 0)
        return width / SCALE

    def text(self, x, y, text, font, fill, *, align="left", tracking=0.0) -> float:
        """Draw one line with its baseline at y. Returns the width drawn."""
        width = self.measure(text, font, tracking)
        if align == "right":
            x -= width
        if not tracking:
            self.draw.text((x * SCALE, y * SCALE), text, font=font, fill=fill, anchor="ls")
            return width
        cursor = x * SCALE
        for character in text:
            self.draw.text((cursor, y * SCALE), character, font=font, fill=fill, anchor="ls")
            cursor += text_length(character, font) + tracking * font.size
        return width

    def rect(self, box, fill) -> None:
        self.draw.rectangle([value * SCALE for value in box], fill=fill)

    def box(self, box, *, radius, fill=None, outline=None, width=1.5) -> None:
        self.draw.rounded_rectangle(
            [value * SCALE for value in box],
            radius=radius * SCALE,
            fill=fill,
            outline=outline,
            width=round(width * SCALE),
        )

    def logo(self, x, y, height) -> float:
        """Paste the monogram with its top left corner at x, y. Returns its width."""
        logo = load_logo(height)
        self.image.paste(logo, (round(x * SCALE), round(y * SCALE)))
        return logo.width / SCALE

    def label(self, x, y, text, *, colour, fill=None, outline, radius, size=17,
              weight=500, tracking=0.0, pad=16, height=40) -> float:
        """Draw a boxed mono label with its top left corner at x, y. Returns its width."""
        font = load_font("mono", size, weight)
        width = self.measure(text, font, tracking) + 2 * pad
        self.box((x, y, x + width, y + height), radius=radius, fill=fill, outline=outline)
        self.text(x + pad, y + height / 2 + size * 0.36, text, font, colour, tracking=tracking)
        return width

    def finish(self) -> Image.Image:
        """Scale down to the final size and to a 256 colour palette.

        The cards are flat colour and text, so the palette costs nothing visible
        and makes the files less than half the size.
        """
        image = self.image.reduce(SCALE)
        return image.quantize(
            colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE
        )


def wrap(words: list[str], font: ImageFont.FreeTypeFont, max_width: float) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}" if current else word
        if current and Canvas.measure(candidate, font) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def balanced_wrap(text: str, font: ImageFont.FreeTypeFont, max_width: float) -> list[str]:
    """Wrap to the fewest lines that fit, then even out the line lengths."""
    words = text.split()
    lines = wrap(words, font, max_width)
    low, high = max_width / 2, max_width
    while high - low > 4:
        middle = (low + high) / 2
        attempt = wrap(words, font, middle)
        fits = all(Canvas.measure(line, font) <= max_width for line in attempt)
        if len(attempt) <= len(lines) and fits:
            lines, high = attempt, middle
        else:
            low = middle
    return lines


def shorten(text: str, font: ImageFont.FreeTypeFont, max_width: float) -> str:
    """Cut text to max_width, ending in an ellipsis if anything was removed."""
    if Canvas.measure(text, font) <= max_width:
        return text
    while text and Canvas.measure(f"{text}…", font) > max_width:
        text = text[:-1]
    return f"{text.rstrip(' ,.;:-—')}…"


def fit_title(text, *, sizes, weight, max_width, max_height, leading):
    """Pick the largest size at which the title fits its box."""
    sizes = list(sizes)
    for size in sizes:
        font = load_font("display", size, weight)
        lines = balanced_wrap(text, font, max_width)
        widest = max(Canvas.measure(line, font) for line in lines)
        if widest <= max_width and len(lines) * size * leading <= max_height:
            return font, size, lines

    # Too long even at the smallest size: keep the lines that fit and cut the rest.
    size = sizes[-1]
    font = load_font("display", size, weight)
    lines = wrap(text.split(), font, max_width)
    kept = lines[: int(max_height // (size * leading))]
    if len(kept) < len(lines):
        kept[-1] = shorten(f"{kept[-1]} {lines[len(kept)]}", font, max_width)
    kept = [shorten(line, font, max_width) for line in kept]
    return font, size, kept


def draw_header(canvas: Canvas, edge: str) -> None:
    """The parts every card shares: coloured edge, monogram and site name."""
    canvas.rect((0, 0, EDGE, HEIGHT), edge)
    x = MARGIN + canvas.logo(MARGIN, 60, 46) + 16
    font = load_font("display", 27, 600)
    x += canvas.text(x, 93, "Argus ", font, INK)
    x += canvas.text(x, 93, "· ", font, CYAN)
    canvas.text(x, 93, "Proof of Possession", font, INK)


def draw_footer(canvas: Canvas, host: str, facts: list[tuple[str, str]]) -> None:
    """A rule, labelled facts on the left and the site address on the right."""
    canvas.rect((MARGIN, 498, WIDTH - MARGIN, 499.5), LINE_STRONG)
    host_font = load_font("mono", 22, 500)
    canvas.text(WIDTH - MARGIN, 574, host, host_font, CYAN, align="right")

    label_font = load_font("mono", 14, 500)
    value_font = load_font("display", 25, 500)
    gap = 44
    room = WIDTH - 2 * MARGIN - canvas.measure(host, host_font) - 56
    # The last fact takes whatever the others leave, so short ones keep their width.
    widths = [min(canvas.measure(value, value_font), 250) for _, value in facts]
    x = MARGIN
    for index, (label, value) in enumerate(facts):
        others = sum(widths[index + 1:]) + gap * (len(facts) - index - 1)
        value = shorten(value, value_font, max(room - (x - MARGIN) - others, 60))
        canvas.text(x, 537, label.upper(), label_font, INK_FAINT, tracking=0.18)
        x += max(canvas.text(x, 574, value, value_font, INK), 70) + gap


def draw_block(canvas: Canvas, labels, title: str, *, colour=INK, note: str = "") -> None:
    """A row of labels with the title under it, centred between header and footer."""
    font, size, lines = fit_title(
        title, sizes=range(62, 37, -4), weight=600,
        max_width=WIDTH - 2 * MARGIN, max_height=236, leading=1.1,
    )
    leading = size * 1.1
    note_height = 50 if note else 0
    height = 40 + 30 + len(lines) * leading + note_height
    top = 132 + (366 - height) / 2

    labels(top)
    baseline = top + 40 + 30 + size * 0.8
    for line in lines:
        canvas.text(MARGIN, baseline, line, font, colour)
        baseline += leading
    if note:
        canvas.text(MARGIN, baseline + 10, note, load_font("display", 25, 400), INK_MUTE)


def draw_advisory_card(spec: dict) -> Image.Image:
    colour = SEVERITY_COLOURS[spec["severity_key"]]
    canvas = Canvas(PAPER)
    draw_header(canvas, colour)
    if spec["advisory"]:
        font = load_font("mono", 22, 500)
        canvas.text(WIDTH - MARGIN, 92, spec["advisory"], font, INK_MUTE, align="right")

    def labels(top: float) -> None:
        x = MARGIN
        x += canvas.label(
            x, top, spec["severity"].upper(), colour=colour, fill=tint(colour, 18),
            outline=colour, radius=20, weight=600, tracking=0.14, pad=20,
        ) + 14
        if spec["state"]:
            x += canvas.label(
                x, top, spec["state"], colour=INK_MUTE, outline=LINE_STRONG, radius=8
            ) + 18
        canvas.text(x, top + 26, spec["date"], load_font("mono", 18, 400), INK_FAINT)

    draw_block(canvas, labels, spec["title"])

    # Several CVEs do not fit: show the first and how many more there are.
    cves = [cve.strip() for cve in spec["cve"].split(",") if cve.strip()]
    cve = f"{cves[0]} +{len(cves) - 1}" if len(cves) > 1 else spec["cve"]
    facts = [("Vendor", spec["vendor"]), ("Product", spec["product"]), ("CVE", cve)]
    draw_footer(canvas, spec["host"], [fact for fact in facts if fact[1]])
    return canvas.finish()


def draw_embargo_card(spec: dict) -> Image.Image:
    colour = SEVERITY_COLOURS["info"]
    canvas = Canvas(PAPER)
    draw_header(canvas, colour)
    if spec["advisory"]:
        font = load_font("mono", 22, 500)
        canvas.text(WIDTH - MARGIN, 92, spec["advisory"], font, INK_MUTE, align="right")

    def labels(top: float) -> None:
        canvas.label(
            MARGIN, top, "EMBARGO", colour=INK_MUTE, fill=tint(colour, 26),
            outline=colour, radius=20, weight=600, tracking=0.14, pad=20,
        )

    draw_block(
        canvas, labels, "Under coordinated disclosure",
        note="Technical details are withheld until disclosure is permitted.",
    )

    facts = [("Vendor", spec["vendor"]), ("Product", spec["product"])]
    draw_footer(canvas, spec["host"], [fact for fact in facts if fact[1]])
    return canvas.finish()


def draw_site_card(spec: dict) -> Image.Image:
    canvas = Canvas(PAPER)
    draw_header(canvas, CYAN)
    canvas.logo(WIDTH - MARGIN - load_logo(300).width / SCALE, 150, 300)

    canvas.text(
        MARGIN, 188, spec["subtitle"].upper(), load_font("mono", 20, 500), CYAN, tracking=0.22
    )
    headline = load_font("display", 92, 600)
    canvas.text(MARGIN - 4, 286, "Proof of", headline, INK)
    canvas.text(MARGIN - 4, 380, "Possession.", headline, CYAN)

    number_font = load_font("display", 56, 600)
    label_font = load_font("mono", 15, 500)
    x = MARGIN
    for number, label, colour in (
        (spec["total"], "Advisories", INK),
        (spec["critical"], "Critical", SEVERITY_COLOURS["critical"]),
        (spec["high"], "High", GOLD),
    ):
        width = canvas.text(x, 518, str(number), number_font, colour)
        label_width = canvas.text(x, 552, label.upper(), label_font, INK_FAINT, tracking=0.18)
        x += max(width, label_width) + 52

    canvas.text(
        WIDTH - MARGIN, 574, spec["host"], load_font("mono", 22, 500), CYAN, align="right"
    )
    return canvas.finish()


DRAWERS = {
    "advisory": draw_advisory_card,
    "embargo": draw_embargo_card,
    "site": draw_site_card,
}


def cache_path(spec: dict) -> Path:
    payload = json.dumps(spec, sort_keys=True, ensure_ascii=False) + fingerprint()
    return CACHE_DIR / f"{hashlib.sha256(payload.encode()).hexdigest()}.png"


def render(job: tuple[dict, str]) -> None:
    """Draw one card into the cache. Large batches run this in worker processes."""
    spec, target = job
    image = DRAWERS[spec["kind"]](spec)
    partial = Path(f"{target}.{os.getpid()}.tmp")
    image.save(partial, "PNG", optimize=True)
    partial.replace(target)


def render_all(jobs: list[tuple[dict, str]]) -> None:
    if len(jobs) >= PARALLEL_FROM and (os.cpu_count() or 1) > 1:
        # Workers are started fresh and import this module by name, so it has to
        # be on the path they inherit.
        plugin_dir = str(Path(__file__).resolve().parent)
        if plugin_dir not in sys.path:
            sys.path.append(plugin_dir)
        try:
            context = multiprocessing.get_context("spawn")
            with ProcessPoolExecutor(mp_context=context) as pool:
                list(pool.map(render, jobs, chunksize=8))
            return
        except (BrokenProcessPool, ImportError, OSError, pickle.PicklingError) as error:
            # A real drawing error shows up again below and stops the build.
            logger.warning("social_cards: no worker processes (%s), drawing one by one", error)
    for job in jobs:
        render(job)


def publish(cached: Path, destination: Path) -> None:
    size = cached.stat().st_size
    if size > MAX_BYTES:
        cached.unlink()
        raise RuntimeError(
            f"social card {destination.name} is {size} bytes, over the {MAX_BYTES} byte limit"
        )
    shutil.copyfile(cached, destination)


def field(article, name: str) -> str:
    return " ".join(str(article.metadata.get(name) or "").split())


def is_embargoed(article) -> bool:
    return field(article, "embargo").lower() == "true"


def severity_key(article) -> str:
    """The severity class, worked out the same way as in the templates."""
    words = field(article, "severity").lower().replace("/", " ").split()
    return words[0] if words and words[0] in SEVERITY_COLOURS else "info"


def article_spec(article, host: str) -> dict:
    if is_embargoed(article):
        # Nothing else may be read here: see the embargo note at the top.
        return {
            "kind": "embargo",
            "advisory": field(article, "advisory"),
            "vendor": field(article, "vendor"),
            "product": field(article, "product"),
            "host": host,
        }
    return {
        "kind": "advisory",
        "advisory": field(article, "advisory"),
        "title": " ".join(str(article.title).split()),
        "severity": field(article, "severity") or "Info",
        "severity_key": severity_key(article),
        "state": field(article, "state"),
        "date": article.date.strftime("%Y-%m-%d"),
        "vendor": field(article, "vendor"),
        "product": field(article, "product"),
        "cve": field(article, "cve"),
        "host": host,
    }


def site_spec(generator, host: str) -> dict:
    """The home page totals. Severity counts leave out advisories under embargo."""
    disclosed = [article for article in generator.articles if not is_embargoed(article)]
    return {
        "kind": "site",
        "subtitle": generator.settings.get("SITESUBTITLE") or "",
        "total": len(generator.articles),
        "critical": sum(severity_key(article) == "critical" for article in disclosed),
        "high": sum(severity_key(article) == "high" for article in disclosed),
        "host": host,
    }


def generate_cards(generator, writer=None) -> None:
    host = urlsplit(generator.settings.get("SITEURL") or "").netloc or FALLBACK_HOST
    output = Path(generator.output_path) / "social"

    cards = {"site": site_spec(generator, host)}
    for article in [*generator.articles, *getattr(generator, "hidden_articles", [])]:
        if article.slug in cards:
            raise RuntimeError(f"two pages want the social card {article.slug}.png")
        cards[article.slug] = article_spec(article, host)

    cached = {name: cache_path(spec) for name, spec in cards.items()}
    jobs = {
        str(path): (cards[name], str(path))
        for name, path in cached.items()
        if not path.is_file()
    }
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    render_all(list(jobs.values()))

    output.mkdir(parents=True, exist_ok=True)
    for name, path in cached.items():
        publish(path, output / f"{name}.png")

    # Drop cards of advisories that were renamed, edited or removed, and anything
    # an interrupted build left behind.
    for stale in set(CACHE_DIR.iterdir()) - set(cached.values()):
        stale.unlink()

    logger.info(
        "social_cards: wrote %d cards to %s (%d drawn, %d from cache)",
        len(cards), output, len(jobs), len(cards) - len(jobs),
    )


def register() -> None:
    signals.article_writer_finalized.connect(generate_cards)
