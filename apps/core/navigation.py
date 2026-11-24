"""
The main menu (sidebar): one list, in the order of daily use (decided 24-11-2026, docs/design-reference.md).

Each person sees only the items their role allows in the active institute. Templates get the ready list as
`nav_items` (context processor `menu` below); nothing in a template decides who sees what.

To add an item, add one line in the right place, for example under Setup:
    Item("add_existing", _("Add existing student"), "students:import", "user-round-plus", perm(Perm.STUDENTS_IMPORT)),
"""

from dataclasses import dataclass, field

from django.urls import reverse
from django.utils.functional import SimpleLazyObject
from django.utils.translation import gettext_lazy as _

from .roles import Perm


def perm(*names):
    """Visible with any of these permissions in the active institute."""
    return lambda tenant: any(name in tenant.perms for name in names)


def always(tenant):
    return True


def has_data_tools(tenant):
    return tenant.has_data_tools


def hands_over_own_cash(tenant):
    """The cashier: hands over their own cash and does not count other people's."""
    return Perm.FINANCE_CASH_CLOSE_SUBMIT in tenant.perms and Perm.FINANCE_CASH_CLOSE_VERIFY not in tenant.perms


@dataclass(frozen=True)
class Item:
    key: str
    label: str
    url_name: str  # where the item leads (a section with no URL of its own leads to its first visible sub-item)
    icon: str  # a name from apps/core/icons.py ICONS
    visible: object = always  # tenant -> bool
    children: tuple = ()
    paths: tuple = ()  # more address beginnings that belong to this item (for "you are here")
    group: str = "daily"  # "daily", or "setup" (shown after a line)
    strong: bool = field(default=False)  # shown in bold (Collect fees, the counter's main task)


# Address beginnings of the setup pages (longer beginnings win over a module's own, e.g. /fees/setup/ over /fees/).
SETUP_PATHS = (
    "/setup/", "/data-tools/", "/access/", "/academics/", "/fees/setup/", "/money/setup/", "/students/import/",
    "/documents/types/", "/documents/bulk/", "/scholarships/upload/", "/staff/import/", "/staff/departments/",
    "/staff/designations/", "/staff/holidays/", "/staff/working-days/", "/staff/leave/kinds/", "/staff/leave/year/",
    "/staff/leave/opening-balances/",
)

MENU = (
    Item("home", _("Home"), "home", "house"),
    Item("collect", _("Collect fees"), "finance:collect_search", "hand-coins", perm(Perm.FEES_COLLECT), strong=True,
         paths=("/money/collect/",), children=(
             Item("collections", _("Collections"), "finance:collections", "receipt-indian-rupee", perm(Perm.FEES_COLLECT)),
             Item("hand_over", _("Hand over my cash"), "finance:hand_over", "banknote", hands_over_own_cash),
         )),
    Item("new_admission", _("New admission"), "students:create", "user-plus", perm(Perm.STUDENTS_EDIT)),
    Item("students", _("Students"), "students:list", "graduation-cap", perm(Perm.STUDENTS_VIEW), paths=("/students/",)),
    Item("fees_due", _("Fees due"), "fees:due", "indian-rupee", perm(Perm.FEES_DUE_LIST), paths=("/fees/",)),
    Item("documents", _("Documents"), "documents:missing", "folder-open", perm(Perm.DOCUMENTS_VIEW),
         paths=("/documents/missing/",)),
    Item("scholarships", _("Scholarships"), "scholarships:list", "award", perm(Perm.SCHOLARSHIPS_VIEW),
         paths=("/scholarships/",)),
    Item("exams", _("Exams"), "exams:list", "clipboard-list", perm(Perm.EXAMS_VIEW), paths=("/exams/",)),
    Item("staff", _("Staff and leave"), "staff:list", "users", perm(Perm.STAFF_VIEW), paths=("/staff/",), children=(
        Item("attendance", _("Daily attendance"), "staff:attendance", "calendar-check", perm(Perm.STAFF_ATTENDANCE)),
        Item("attendance_month", _("Monthly attendance sheet"), "staff:attendance_month", "calendar-days",
             perm(Perm.STAFF_VIEW)),
        Item("leave", _("Leave"), "staff:leave_list", "calendar-x", perm(Perm.STAFF_VIEW), paths=("/staff/leave/",)),
    )),
    Item("money", _("Money and reports"), "", "chart-column", paths=("/money/", "/dashboard/"), children=(
        Item("dashboard", _("Dashboard"), "dashboards:home", "layout-dashboard",
             perm(Perm.FINANCE_TODAY, Perm.DASHBOARD_STUDENTS), paths=("/dashboard/",)),
        Item("today", _("Today's money"), "finance:today", "wallet", perm(Perm.FINANCE_TODAY)),
        Item("cheques", _("Cheques and DDs"), "finance:cheques", "file-check", perm(Perm.FINANCE_CHEQUES)),
        Item("refunds", _("Refunds"), "finance:refunds", "undo-2", perm(Perm.FEES_REFUND_ASK), paths=("/money/refunds/",)),
        Item("count_cash", _("Count cash"), "finance:cash_closes", "banknote", perm(Perm.FINANCE_CASH_CLOSE_VERIFY),
             paths=("/money/cash-closes/", "/money/deposit/")),
        Item("all_institutes", _("All institutes"), "dashboards:combined", "building", perm(Perm.COMBINED_VIEW)),
    )),
    # Setup: tools for the one person who sets the portal up. Its pages live under several modules; they all count
    # as "Setup" in the menu. (To add an item here, e.g. "Add existing student", add one Item(...) in children.)
    Item("setup", _("Setup"), "core:data_tools", "settings", has_data_tools, group="setup", paths=SETUP_PATHS),
)


def _url(item):
    return reverse(item.url_name)


def _matches(item, path):
    """Length of the longest address beginning of this item that `path` starts with (0 = no match)."""
    starts = [p for p in (*item.paths, _url(item) if item.url_name else None) if p]
    best = 0
    for start in starts:
        if start == "/" and path != "/":
            continue  # Home matches only itself
        if path == start or (start != "/" and path.startswith(start)):
            best = max(best, len(start))
    return best


def build(request, menu=MENU):
    """
    The menu for this request: a list of dicts (key, label, url, icon, strong, group, current, open, children).
    `current` marks the item for the page you are on (the longest matching address wins), `open` a section whose
    sub-items are shown.
    """
    tenant = getattr(request, "tenant", None)
    user = getattr(request, "user", None)
    if tenant is None or user is None or not user.is_authenticated:
        return []
    path = request.path
    entries = []
    for item in menu:
        children = [c for c in item.children if c.visible(tenant)]
        if not item.url_name and not children:
            continue  # a section with nothing to show
        if item.url_name and not item.visible(tenant):
            continue
        entries.append((item, children))

    candidates = []  # (how much of the address matches, 1 for a sub-item so it wins a tie, key)
    for item, children in entries:
        if item.url_name:
            score = _matches(item, path)
        else:  # a section without a page of its own: only its address beginnings
            score = max([len(p) for p in item.paths if path.startswith(p)] or [0])
        candidates.append((score, 0, item.key))
        candidates += [(_matches(child, path), 1, child.key) for child in children]
    best = max(candidates, default=(0, 0, None))
    current_key = best[2] if best[0] else None

    result = []
    for item, children in entries:
        child_dicts = [{
            "key": c.key, "label": c.label, "url": _url(c), "icon": c.icon, "strong": c.strong,
            "current": c.key == current_key, "children": [],
        } for c in children]
        in_section = item.key == current_key or any(c["current"] for c in child_dicts)
        result.append({
            "key": item.key, "label": item.label, "icon": item.icon, "strong": item.strong, "group": item.group,
            "url": _url(item) if item.url_name else child_dicts[0]["url"],
            "has_page": bool(item.url_name),  # False: a section that leads to its first sub-item
            "current": item.key == current_key,
            "open": in_section,
            "children": child_dicts,
        })
    return result


def menu(request):
    """
    Context processor (worked out only when a template uses it):
      nav_items:  the whole menu;
      nav_groups: the same items in groups (daily work, then Setup after a line), empty groups left out.
    """
    items = SimpleLazyObject(lambda: build(request))
    groups = SimpleLazyObject(lambda: [g for g in ([i for i in items if i["group"] == "daily"],
                                                    [i for i in items if i["group"] == "setup"]) if g])
    return {"nav_items": items, "nav_groups": groups}
