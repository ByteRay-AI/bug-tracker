AUTHOR = "Argus"
SITENAME = "Argus Proof of Possession"
SITESUBTITLE = "Public Security Advisories"
SITEURL = ""

# Shown in link previews and search results for pages without their own summary.
SITE_DESCRIPTION = (
    "Public security advisories from Argus. Coordinated vulnerability "
    "disclosures with findings, impact and remediation."
)
# Optional X account for the twitter:site tag, e.g. "@handle". Empty leaves the tag out.
TWITTER_HANDLE = ""

PATH = "content"

# Each Markdown file under content/advisories/ becomes one advisory.
ARTICLE_PATHS = ["advisories"]

TIMEZONE = "America/Los_Angeles"

DEFAULT_LANG = "en"

# --- Custom theme ---------------------------------------------------------
THEME = "themes/argus"

# Draws output/social/*.png, the images shown when a link is shared.
PLUGIN_PATHS = ["plugins"]
PLUGINS = ["social_cards"]

# --- Favicon --------------------------------------------------------------
# The same icon files byteray.co.uk serves, copied to the site root so that
# /favicon.ico resolves for clients that never read the <link> tags.
STATIC_PATHS = ["extra"]
EXTRA_PATH_METADATA = {
    "extra/favicon.ico": {"path": "favicon.ico"},
    "extra/favicon.svg": {"path": "favicon.svg"},
    "extra/apple-touch-icon.png": {"path": "apple-touch-icon.png"},
}

# Clean, dated URLs for each advisory, e.g. /advisory/2026-06-05-some-bug.html
ARTICLE_URL = "advisory/{slug}.html"
ARTICLE_SAVE_AS = "advisory/{slug}.html"

# Newest advisories first (this is Pelican's default, set explicitly for clarity).
ARTICLE_ORDER_BY = "reversed-date"

DEFAULT_DATE_FORMAT = "%Y-%m-%d"

# --- Feeds ----------------------------------------------------------------
# Disabled during development; enable in publishconf.py for production.
FEED_ALL_ATOM = None
CATEGORY_FEED_ATOM = None
TRANSLATION_FEED_ATOM = None
AUTHOR_FEED_ATOM = None
AUTHOR_FEED_RSS = None

# --- Navigation -----------------------------------------------------------
LINKS = (
    ("Home", "/"),
)

SOCIAL = ()

DEFAULT_PAGINATION = 25

# Emit a single JSON manifest of all published advisories for client-side
# vendor/severity filtering on the home page across all pages.
DIRECT_TEMPLATES = [
    "index",
    "tags",
    "categories",
    "authors",
    "archives",
    "advisories_data",
]
ADVISORIES_DATA_SAVE_AS = "advisories.json"
ADVISORIES_DATA_URL = "advisories.json"

# Uncomment following line if you want document-relative URLs when developing
# RELATIVE_URLS = True
