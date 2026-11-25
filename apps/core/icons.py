"""
Icons: Lucide (ISC licence, plus MIT for the icons it took from Feather), self-hosted, never from a CDN.

Only the icons named here are kept, in one file (a "sprite") that every page loads once:
    static/vendor/lucide-<version>/icons/<name>.svg   the original files, from the checked package
    static/vendor/lucide-<version>/sprite.svg         built from them: `manage.py build_icons`
    static/vendor/lucide-<version>/LICENSE            both licence notices

In a template:  {% load icons %}{% icon "users" %} Staff
An icon is always shown next to its words (docs/design-reference.md), so it is hidden from screen readers.

To add an icon: copy its SVG from the same Lucide version (the lucide-static package, checksum checked as in
static/vendor/lucide-<version>/README.md) into icons/, add its name below, and run `manage.py build_icons`.
To update Lucide: put the new version in a new folder and change LUCIDE_VERSION.
"""

from apps.core.assets import fresh_static

LUCIDE_VERSION = "1.70.0"
VENDOR_DIR = f"vendor/lucide-{LUCIDE_VERSION}"
SPRITE = f"{VENDOR_DIR}/sprite.svg"

ICONS = frozenset({
    # Sidebar (apps/core/navigation.py)
    "house",                 # Home
    "hand-coins",            # Collect fees
    "user-plus",             # New admission
    "user-round-plus",       # Add existing student (later)
    "graduation-cap",        # Students
    "indian-rupee",          # Fees due
    "folder-open",           # Documents
    "award",                 # Scholarships
    "clipboard-list",        # Exams
    "users",                 # Staff and leave
    "chart-column",          # Money and reports
    "settings",              # Setup
    "building",              # All institutes
    "layout-dashboard",      # Dashboard
    "shield-user",           # Who can use the portal
    "calendar-check",        # Attendance
    "calendar-x",            # Leave
    "calendar-days",         # Monthly attendance sheet
    "wallet",                # Today's money
    "file-check",            # Cheques and DDs
    "panel-left-close",      # Make the menu narrow
    "panel-left-open",       # Make the menu wide / show the narrow menu
    "circle-user",           # the profile button
    "sun-moon",              # Appearance (light or dark)
    # Top bar
    "menu", "arrow-left-right", "key-round", "languages", "log-out",
    # Actions
    "plus", "search", "printer", "download", "upload", "pencil", "check", "x", "arrow-left", "user-minus",
    "file-text", "receipt-indian-rupee", "undo-2", "banknote", "landmark",
    # Messages
    "circle-check", "circle-x", "triangle-exclamation-point", "info", "clock",
})


def sprite_url():
    """The sprite's address, with ?v= so a rebuilt sprite is loaded at once (apps/core/assets.py)."""
    return fresh_static(SPRITE)
