import hashlib
import hmac
import json
import os
import secrets
import uuid
from datetime import date, timedelta
from pathlib import Path

import flet as ft

# ---------- settings (same rules as the web version) ----------
LOAN_DAYS = 14      # default number of days a book can be kept
MAX_LOAN_DAYS = 60  # longest period you can choose when issuing
FINE_PER_DAY = 5.0  # Rs per overdue day
STAFF_ROLES = ("admin", "librarian")

# ---------- design tokens ----------
PRIMARY = "#1D4ED8"
PRIMARY_SOFT = "#DBEAFE"
NAVY = "#172554"
BG = "#F4F6FB"
CARD = "#FFFFFF"
BORDER = "#E5E7EB"
TEXT = "#111827"
MUTED = "#64748B"
GREEN, GREEN_SOFT = "#059669", "#D1FAE5"
RED, RED_SOFT = "#DC2626", "#FEE2E2"
AMBER, AMBER_SOFT = "#B45309", "#FEF3C7"
SKY = "#0EA5E9"
VIOLET = "#7C3AED"

Opt = getattr(ft, "DropdownOption", None) or ft.dropdown.Option


# ---------- passwords ----------
def hash_pw(password, salt=None):
    salt = salt or secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return f"{salt}${digest}"


def check_pw(password, stored):
    try:
        salt, digest = stored.split("$", 1)
    except ValueError:
        return False
    return hmac.compare_digest(hash_pw(password, salt).split("$", 1)[1], digest)


# ---------- storage (works on desktop AND on a phone) ----------
def data_file() -> Path:
    """On a phone the app folder is read-only, so Flet gives a private, permanent
    storage folder via FLET_APP_STORAGE_DATA. On desktop we keep the file next to this script."""
    storage = os.getenv("FLET_APP_STORAGE_DATA")
    base = Path(storage) if storage else Path(__file__).resolve().parent
    base.mkdir(parents=True, exist_ok=True)
    return base / "library_data.json"


DATA_FILE = data_file()
BACKUP_FILE = DATA_FILE.with_suffix(".bak")


def normalize(d):
    """Make sure every table exists and upgrade data saved by the older version of this app."""
    for key in ("books", "members", "loans", "reservations", "users"):
        d.setdefault(key, [])
    today = date.today().isoformat()
    for b in d["books"]:
        if "total_copies" not in b:
            b["total_copies"] = b.pop("copies", 1)
        b.setdefault("category", None)
    for m in d["members"]:
        m.setdefault("email", None)
        m.setdefault("joined_on", today)
    for l in d["loans"]:
        for old, new in (("issued", "issued_on"), ("due", "due_on"), ("returned", "returned_on")):
            if old in l:
                l[new] = l.pop(old)
        l.setdefault("returned_on", None)
        l.setdefault("fine", 0)
    if not d["users"]:  # demo accounts - same as the web version
        d["users"] = [
            {"username": "admin", "password_hash": hash_pw("admin123"), "role": "admin"},
            {"username": "librarian", "password_hash": hash_pw("lib123"), "role": "librarian"},
        ]
    return d


def load():
    for path in (DATA_FILE, BACKUP_FILE):  # fall back to the backup if the main file is damaged
        if path.exists():
            try:
                return normalize(json.loads(path.read_text(encoding="utf-8")))
            except Exception:
                continue
    return normalize({})


def save(data):
    """Atomic save: temp file -> keep a backup -> swap in. A crash can't leave a half-written file."""
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    if DATA_FILE.exists():
        try:
            BACKUP_FILE.write_bytes(DATA_FILE.read_bytes())
        except Exception:
            pass
    os.replace(tmp, DATA_FILE)


def new_id():
    return uuid.uuid4().hex[:8]


def calc_fine(due_iso, end=None):
    late = ((end or date.today()) - date.fromisoformat(due_iso)).days
    return max(late, 0) * FINE_PER_DAY


def main(page: ft.Page):
    page.title = "Library Desk(Riva)"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.theme = ft.Theme(color_scheme_seed=PRIMARY)
    page.bgcolor = BG
    page.padding = 0
    page.window.width = 1100
    page.window.height = 780
    page.window.min_width = 360
    page.window.min_height = 560

    data = load()
    users, books, members = data["users"], data["books"], data["members"]
    loans, reservations = data["loans"], data["reservations"]
    state = {"user": None}

    def is_staff():
        return bool(state["user"]) and state["user"]["role"] in STAFF_ROLES

    # ---------- data helpers ----------
    def active_loans():
        return [l for l in loans if not l["returned_on"]]

    def find(items, item_id):
        return next((x for x in items if x["id"] == item_id), None)

    def available(book):
        return book["total_copies"] - sum(1 for l in active_loans() if l["book_id"] == book["id"])

    def overdue_chips(l):
        fine = calc_fine(l["due_on"])
        if fine <= 0:
            return [chip("On time", GREEN, GREEN_SOFT)]
        return [chip(f"Overdue {fine / FINE_PER_DAY:.0f}d", RED, RED_SOFT),
                chip(f"Fine Rs. {fine:.2f}", VIOLET, "#EDE9FE")]

    def title_of(bid):
        b = find(books, bid)
        return b["title"] if b else "(deleted)"

    def name_of(mid):
        m = find(members, mid)
        return m["name"] if m else "(deleted)"

    # ---------- status banner ----------
    status = ft.Text("", weight=ft.FontWeight.W_600, size=14, expand=True)
    status_icon = ft.Icon(ft.Icons.CHECK_CIRCLE, size=20)
    status_box = ft.Container(
        content=ft.Row([status_icon, status], spacing=10),
        padding=ft.Padding.only(left=16, right=16, top=10, bottom=10),
        margin=ft.Margin.only(left=12, right=12, bottom=8),
        border_radius=12, visible=False,
    )

    def say(msg, ok=True):
        status.value = msg
        status.color = GREEN if ok else RED
        status_icon.name = ft.Icons.CHECK_CIRCLE if ok else ft.Icons.ERROR
        status_icon.color = GREEN if ok else RED
        status_box.bgcolor = GREEN_SOFT if ok else RED_SOFT
        status_box.visible = True
        page.update()

    def saved(msg):
        """Write to disk, then show success only if the save really worked."""
        try:
            save(data)
        except Exception as ex:
            say(f"Could not save data: {ex}", False)
            return False
        say(msg)
        return True

    # ---------- reusable UI pieces ----------
    def card(content, padding=16):
        return ft.Container(
            content=content, padding=padding,
            bgcolor=CARD, border_radius=16, border=ft.Border.all(1, BORDER),
            shadow=ft.BoxShadow(blur_radius=10, offset=ft.Offset(0, 2),
                                color=ft.Colors.with_opacity(0.05, ft.Colors.BLACK)),
        )

    def header(text, subtitle=""):
        controls = [ft.Text(text, size=26, weight=ft.FontWeight.BOLD, color=TEXT)]
        if subtitle:
            controls.append(ft.Text(subtitle, size=13, color=MUTED))
        return ft.Column(controls, spacing=2)

    def section(text):
        return ft.Text(text, size=18, weight=ft.FontWeight.BOLD, color=TEXT)

    def field(**kw):
        return ft.TextField(border_radius=10, border_color=BORDER, focused_border_color=PRIMARY,
                            bgcolor=CARD, filled=True, **kw)

    def dropdown(**kw):
        return ft.Dropdown(border_radius=10, border_color=BORDER, focused_border_color=PRIMARY, **kw)

    def button(text, icon, on_click, color=PRIMARY, **kw):
        return ft.FilledButton(
            text, icon=icon, on_click=on_click,
            style=ft.ButtonStyle(bgcolor=color, color=ft.Colors.WHITE,
                                 shape=ft.RoundedRectangleBorder(radius=10)),
            **kw,
        )

    def chip(text, fg, bg):
        return ft.Container(
            ft.Text(text, size=12, weight=ft.FontWeight.W_600, color=fg),
            bgcolor=bg, border_radius=20,
            padding=ft.Padding.only(left=10, right=10, top=3, bottom=3),
        )

    def item_card(title_text, lines=(), chips=(), trailing=None):
        body = [ft.Text(title_text, size=16, weight=ft.FontWeight.W_600, color=TEXT)]
        body += [ft.Text(t, size=13, color=MUTED) for t in lines]
        if chips:
            body.append(ft.Row(list(chips), spacing=6, wrap=True))
        row = [ft.Column(body, spacing=4, expand=True)]
        if trailing is not None:
            row.append(trailing)
        c = card(ft.Row(row, vertical_alignment=ft.CrossAxisAlignment.CENTER), padding=14)
        c.col = 12  # always one card per row (vertical list)
        return c

    def empty_state(icon, text):
        c = card(
            ft.Column([ft.Icon(icon, size=44, color=BORDER), ft.Text(text, color=MUTED, size=14)],
                      horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=8),
            padding=32,
        )
        c.col = 12
        return c

    def grid():
        return ft.ResponsiveRow(spacing=12, run_spacing=12)

    # =====================================================================
    # DASHBOARD
    # =====================================================================
    welcome = ft.Text("", size=26, weight=ft.FontWeight.BOLD, color=TEXT)
    welcome_sub = ft.Text("", size=13, color=MUTED)
    stats_row = ft.ResponsiveRow(spacing=12, run_spacing=12)
    recent_box = grid()

    def stat_card(label, value, color, icon):
        return ft.Container(
            card(ft.Column(
                [ft.Container(ft.Icon(icon, color=color, size=24), padding=10, border_radius=12,
                              bgcolor=ft.Colors.with_opacity(0.12, color)),
                 ft.Text(str(value), size=26, weight=ft.FontWeight.BOLD, color=TEXT),
                 ft.Text(label, size=12, color=MUTED)],
                spacing=4)),
            col={"xs": 6, "md": 4, "xl": 2.4},
        )

    def refresh_dashboard():
        act = active_loans()
        today = date.today().isoformat()
        overdue = sum(1 for l in act if l["due_on"] < today)
        fines = sum(calc_fine(l["due_on"]) for l in act)
        stats_row.controls = [
            stat_card("Books (copies)", sum(b["total_copies"] for b in books), PRIMARY, ft.Icons.MENU_BOOK),
            stat_card("Members", len(members), SKY, ft.Icons.GROUPS),
            stat_card("Borrowed", len(act), AMBER, ft.Icons.BOOKMARK),
            stat_card("Overdue", overdue, RED, ft.Icons.WARNING_AMBER),
            stat_card("Fines pending (Rs.)", f"{fines:.2f}", VIOLET, ft.Icons.PAYMENTS),
        ]
        recent = list(reversed(act))[:8]
        recent_box.controls = [
            item_card(title_of(l["book_id"]),
                      [name_of(l["member_id"]), f"Issued {l['issued_on']}  •  Due {l['due_on']}"],
                      overdue_chips(l))
            for l in recent
        ] or [empty_state(ft.Icons.BOOKMARK_BORDER, "No active loans.")]

    dashboard_view = ft.ListView(
        [ft.Column([welcome, welcome_sub], spacing=2),
         stats_row, section("Currently borrowed"), recent_box],
        spacing=16, expand=True, padding=16)

    # =====================================================================
    # BOOKS  (title, author, category, copies, search)
    # =====================================================================
    b_title = field(label="Title *", col={"xs": 12, "md": 4})
    b_author = field(label="Author", col={"xs": 12, "md": 4})
    b_category = field(label="Category", col={"xs": 12, "md": 4})
    b_copies = field(label="Total copies", value="1", col={"xs": 5, "md": 4},
                     keyboard_type=ft.KeyboardType.NUMBER)
    b_search = field(label="Search title, author or category", prefix_icon=ft.Icons.SEARCH,
                     on_change=lambda e: refresh_books())
    books_box = grid()

    def add_book(e):
        t = (b_title.value or "").strip()
        if not t:
            say("Title is required.", False)
            return
        try:
            copies = max(1, int(b_copies.value))
        except (TypeError, ValueError):
            copies = 1
        books.append({"id": new_id(), "title": t, "author": (b_author.value or "").strip(),
                      "category": (b_category.value or "").strip(),
                      "total_copies": copies})
        b_title.value = b_author.value = b_category.value = ""
        b_copies.value = "1"
        refresh_all()
        saved("Book added.")

    def refresh_books():
        q = (b_search.value or "").strip().lower()
        cards = []
        for b in sorted(books, key=lambda x: x["title"].lower()):
            hay = " ".join(str(b.get(k) or "") for k in ("title", "author", "category")).lower()
            if q not in hay:
                continue
            av = available(b)
            chips = [chip("Available", GREEN, GREEN_SOFT) if av > 0 else chip("Not available", RED, RED_SOFT),
                     chip(f"{b['total_copies']} copies", MUTED, BG)]
            if b.get("category"):
                chips.append(chip(b["category"], PRIMARY, PRIMARY_SOFT))
            lines = [f"by {b['author']}" if b.get("author") else "Author: -"]
            cards.append(item_card(b["title"], lines, chips))
        books_box.controls = cards or [empty_state(ft.Icons.MENU_BOOK_OUTLINED, "No books found.")]

    add_book_card = card(ft.Column([
        section("Add a book"),
        ft.ResponsiveRow(
            [b_title, b_author, b_category, b_copies,
             button("Add book", ft.Icons.ADD, add_book, col={"xs": 7, "md": 4})],
            spacing=10, run_spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER)],
        spacing=12))

    books_view = ft.ListView(
        [header("Book catalogue"), b_search, add_book_card, books_box],
        spacing=14, expand=True, padding=16)

    # =====================================================================
    # MEMBERS  (staff only: name, email, phone, joined date)
    # =====================================================================
    m_name = field(label="Full name *", col={"xs": 12, "md": 4})
    m_email = field(label="Email", col={"xs": 12, "md": 4}, keyboard_type=ft.KeyboardType.EMAIL)
    m_phone = field(label="Phone", col={"xs": 12, "md": 4}, keyboard_type=ft.KeyboardType.PHONE)
    members_box = grid()

    def add_member(e):
        name = (m_name.value or "").strip()
        if not name:
            say("Member name is required.", False)
            return
        email = (m_email.value or "").strip() or None
        if email and any((m.get("email") or "").lower() == email.lower() for m in members):
            say("That email is already registered.", False)
            return
        members.append({"id": new_id(), "name": name, "email": email,
                        "phone": (m_phone.value or "").strip(), "joined_on": date.today().isoformat()})
        m_name.value = m_email.value = m_phone.value = ""
        refresh_all()
        saved("Member registered.")

    def refresh_members():
        cards = []
        for m in sorted(members, key=lambda x: x["name"].lower()):
            n = sum(1 for l in active_loans() if l["member_id"] == m["id"])
            cards.append(item_card(
                m["name"],
                [m.get("email") or "No email", m.get("phone") or "No phone", f"Joined {m['joined_on']}"],
                [chip(f"{n} borrowed", PRIMARY, PRIMARY_SOFT) if n else chip("No books", MUTED, BG)]))
        members_box.controls = cards or [empty_state(ft.Icons.GROUPS_OUTLINED, "No members yet.")]

    members_view = ft.ListView(
        [header("Members"),
         card(ft.Column([
             section("Register member"),
             ft.ResponsiveRow(
                 [m_name, m_email, m_phone,
                  button("Register", ft.Icons.PERSON_ADD, add_member, col={"xs": 12, "md": 4})],
                 spacing=10, run_spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER)],
             spacing=12)),
         members_box],
        spacing=14, expand=True, padding=16)

    # =====================================================================
    # LOANS  (staff only: issue with chosen days, return with fine, history)
    # =====================================================================
    l_member = dropdown(label="Member", col={"xs": 12, "md": 4})
    l_book = dropdown(label="Book (available only)", col={"xs": 12, "md": 4})
    l_days = field(label="Keep for (days)", value=str(LOAN_DAYS), col={"xs": 5, "md": 2},
                   keyboard_type=ft.KeyboardType.NUMBER,
                   on_change=lambda e: update_due_preview())
    due_preview = ft.Text("", color=PRIMARY, weight=ft.FontWeight.W_600, size=13)
    loans_box = grid()
    history_box = grid()

    def parse_days():
        try:
            d = int(l_days.value)
        except (TypeError, ValueError):
            return None
        return d if 1 <= d <= MAX_LOAN_DAYS else None

    def preview_text():
        if parse_days():
            return ""
        return f"Enter a number of days between 1 and {MAX_LOAN_DAYS}."

    def update_due_preview():
        due_preview.value = preview_text()
        page.update()

    def set_days(n):
        l_days.value = str(n)
        update_due_preview()

    quick_days = ft.Row(
        [ft.Text("Quick choose:", size=13, color=MUTED)] +
        [ft.OutlinedButton(label, on_click=lambda e, n=n: set_days(n))
         for label, n in (("7 days", 7), ("14 days", 14), ("1 month", 30))],
        spacing=8, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def issue(e):
        book = find(books, l_book.value)
        member = find(members, l_member.value)
        if not book or not member:
            say("Choose a valid book and member.", False)
            return
        if available(book) < 1:
            say("No available copies of this book.", False)
            return
        days = parse_days()
        if not days:
            say(f"Keep-for days must be between 1 and {MAX_LOAN_DAYS}.", False)
            return
        today = date.today()
        due = today + timedelta(days=days)
        loans.append({"id": new_id(), "book_id": book["id"], "member_id": member["id"],
                      "issued_on": today.isoformat(), "due_on": due.isoformat(),
                      "returned_on": None, "fine": 0})
        l_book.value = l_member.value = None
        l_days.value = str(LOAN_DAYS)
        refresh_all()
        saved(f"Book issued. Due date: {due.isoformat()}")

    def return_book(l):
        fine = calc_fine(l["due_on"])
        l["returned_on"] = date.today().isoformat()
        l["fine"] = fine
        refresh_all()
        saved(f"Book returned. Fine: Rs. {fine:.2f}")

    def refresh_loans():
        due_preview.value = preview_text()
        l_member.options = [Opt(key=m["id"], text=m["name"]) for m in sorted(members, key=lambda x: x["name"].lower())]
        l_book.options = [Opt(key=b["id"], text=b["title"])
                          for b in sorted(books, key=lambda x: x["title"].lower()) if available(b) > 0]
        today = date.today().isoformat()
        cards = []
        for l in sorted(active_loans(), key=lambda x: x["due_on"]):
            cards.append(item_card(
                title_of(l["book_id"]),
                [name_of(l["member_id"]), f"Issued {l['issued_on']}  •  Due {l['due_on']}"],
                overdue_chips(l),
                button("Return", ft.Icons.KEYBOARD_RETURN, lambda e, ll=l: return_book(ll), GREEN)))
        loans_box.controls = cards or [empty_state(ft.Icons.BOOKMARK_BORDER, "No active loans.")]

        returned = [l for l in reversed(loans) if l["returned_on"]][:30]
        history_box.controls = [
            item_card(title_of(l["book_id"]),
                      [name_of(l["member_id"]), f"Returned {l['returned_on']}"],
                      [chip(f"Fine Rs. {l['fine']:.2f}", VIOLET if l["fine"] else MUTED,
                            "#EDE9FE" if l["fine"] else BG)])
            for l in returned
        ] or [empty_state(ft.Icons.HISTORY, "No returned books yet.")]

    loans_view = ft.ListView(
        [header("Issue", f"Fine policy: Rs. {FINE_PER_DAY:.0f} per overdue day."),
         card(ft.Column([
             section("Issue a book"),
             ft.ResponsiveRow(
                 [l_book, l_member, l_days,
                  button("Issue book", ft.Icons.BOOKMARK_ADD, issue, col={"xs": 7, "md": 2})],
                 spacing=10, run_spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
             quick_days,
             due_preview],
             spacing=12)),
         section("Active loans"), loans_box,
         section("Return history"), history_box],
        spacing=14, expand=True, padding=16)

    # =====================================================================
    # RESERVATIONS  (staff create, everyone can view)
    # =====================================================================
    r_book = dropdown(label="Book", col={"xs": 12, "md": 4})
    r_member = dropdown(label="Member", col={"xs": 12, "md": 4})
    r_date = field(label="Needed on (YYYY-MM-DD)", value=date.today().isoformat(),
                   col={"xs": 12, "md": 4}, prefix_icon=ft.Icons.EVENT,
                   keyboard_type=ft.KeyboardType.DATETIME)
    reservations_box = grid()

    def reserve(e):
        if not find(books, r_book.value) or not find(members, r_member.value):
            say("Choose a valid book and member.", False)
            return
        try:
            needed = date.fromisoformat((r_date.value or "").strip())
        except ValueError:
            say("Enter the date as YYYY-MM-DD, e.g. 2026-12-05.", False)
            return
        if needed < date.today():
            say("The reservation date can't be in the past.", False)
            return
        reservations.append({"id": new_id(), "book_id": r_book.value, "member_id": r_member.value,
                             "reserved_on": date.today().isoformat(), "needed_on": needed.isoformat(),
                             "status": "Pending"})
        r_book.value = r_member.value = None
        r_date.value = date.today().isoformat()
        refresh_all()
        saved("Reservation recorded.")

    def refresh_reservations():
        r_book.options = [Opt(key=b["id"], text=b["title"]) for b in sorted(books, key=lambda x: x["title"].lower())]
        r_member.options = [Opt(key=m["id"], text=m["name"]) for m in sorted(members, key=lambda x: x["name"].lower())]
        reservations_box.controls = [
            item_card(title_of(r["book_id"]),
                      [name_of(r["member_id"]),
                       f"Needed on {r['needed_on']}" if r.get("needed_on") else "Needed on: -",
                       f"Reserved on {r['reserved_on']}"],
                      [chip(r["status"], AMBER, AMBER_SOFT)])
            for r in reversed(reservations)
        ] or [empty_state(ft.Icons.EVENT_BUSY, "No reservations.")]

    reserve_card = card(ft.Column([
        section("Create reservation"),
        ft.ResponsiveRow(
            [r_book, r_member, r_date,
             button("Reserve", ft.Icons.EVENT_AVAILABLE, reserve, col={"xs": 12, "md": 4})],
            spacing=10, run_spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER)],
        spacing=12))

    reservations_view = ft.ListView(
        [header("Reservations"), reserve_card, reservations_box],
        spacing=14, expand=True, padding=16)

    # =====================================================================
    # NAVIGATION  (side menu on computers, bottom bar on phones)
    # =====================================================================
    PAGES = [  # label, icon, selected icon, view, staff only?
        ("Home", ft.Icons.DASHBOARD_OUTLINED, ft.Icons.DASHBOARD, dashboard_view, False),
        ("Books", ft.Icons.MENU_BOOK_OUTLINED, ft.Icons.MENU_BOOK, books_view, False),
        ("Members", ft.Icons.GROUPS_OUTLINED, ft.Icons.GROUPS, members_view, True),
        ("Issue", ft.Icons.SWAP_HORIZ, ft.Icons.SWAP_HORIZ, loans_view, True),
        ("Reserve", ft.Icons.EVENT_NOTE_OUTLINED, ft.Icons.EVENT_NOTE, reservations_view, False),
    ]
    current_pages = list(PAGES)
    WIDE_FROM = 800

    content_area = ft.Container(content=dashboard_view, expand=True)

    def refresh_all():
        refresh_dashboard()
        refresh_books()
        refresh_members()
        refresh_loans()
        refresh_reservations()
        page.update()

    def go(index):
        status_box.visible = False
        content_area.content = current_pages[index][3]
        nav_bar.selected_index = index
        nav_rail.selected_index = index
        page.update()

    def bar_dests(pages):
        return [ft.NavigationBarDestination(icon=p[1], selected_icon=p[2], label=p[0]) for p in pages]

    def rail_dests(pages):
        return [ft.NavigationRailDestination(icon=p[1], selected_icon=p[2], label=p[0]) for p in pages]

    nav_bar = ft.NavigationBar(
        selected_index=0, bgcolor=CARD, indicator_color=PRIMARY_SOFT,
        destinations=bar_dests(PAGES),
        on_change=lambda e: go(e.control.selected_index),
    )

    nav_rail = ft.NavigationRail(
        selected_index=0,
        label_type=ft.NavigationRailLabelType.ALL,
        min_width=100, group_alignment=-1,
        bgcolor=CARD, indicator_color=PRIMARY_SOFT,
        destinations=rail_dests(PAGES),
        on_change=lambda e: go(e.control.selected_index),
        expand=True,
    )

    user_label = ft.Text("", size=13, weight=ft.FontWeight.W_600, color=TEXT)
    role_label = ft.Text("", size=12, color=MUTED)

    sidebar = ft.Container(
        content=ft.Column(
            [ft.Container(
                ft.Row([ft.Icon(ft.Icons.LOCAL_LIBRARY, color=PRIMARY, size=28),
                        ft.Text("Library Desk", size=18, weight=ft.FontWeight.BOLD, color=NAVY)], spacing=8),
                padding=ft.Padding.only(left=14, top=20, bottom=16)),
             nav_rail,
             ft.Container(
                 ft.Column([user_label, role_label,
                            ft.TextButton("Logout", icon=ft.Icons.LOGOUT, on_click=lambda e: logout())],
                           spacing=0),
                 padding=ft.Padding.only(left=14, right=8, top=8, bottom=14))],
            spacing=0, expand=True),
        width=170, bgcolor=CARD, border=ft.Border.all(1, BORDER))

    top_bar = ft.Container(
        ft.Row(
            [ft.Row([ft.Icon(ft.Icons.LOCAL_LIBRARY, color=ft.Colors.WHITE, size=24),
                     ft.Text("Library Desk", size=18, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE)],
                    spacing=8),
             ft.IconButton(ft.Icons.LOGOUT, icon_color=ft.Colors.WHITE, tooltip="Logout",
                           on_click=lambda e: logout())],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        bgcolor=NAVY, padding=ft.Padding.only(left=16, right=8, top=4, bottom=4),
    )

    def is_wide():
        if page.width:
            return page.width >= WIDE_FROM
        # width not known yet: phones are narrow, everything else is a computer
        return not str(page.platform).lower().endswith(("android", "ios"))

    def adapt(e=None):
        wide = is_wide()
        sidebar.visible = wide
        nav_bar.visible = not wide
        top_bar.visible = not wide
        page.update()

    page.on_resize = adapt  # re-layout whenever the window is resized or the phone rotates

    body = ft.Row(
        [sidebar, ft.Column([content_area, status_box], expand=True, spacing=0)],
        expand=True, spacing=0,
    )
    app_layout = ft.Column([top_bar, body, nav_bar], expand=True, spacing=0, visible=False)

    # =====================================================================
    # LOGIN / LOGOUT  (roles: admin, librarian = staff; member = view only)
    # =====================================================================
    login_user = field(label="Username", autofocus=True)
    login_pass = field(label="Password", password=True, can_reveal_password=True)
    login_error = ft.Text("", color=RED, size=13, weight=ft.FontWeight.W_600)

    def do_login(e=None):
        uname = (login_user.value or "").strip()
        user = next((u for u in users if u["username"] == uname), None)
        if user and check_pw(login_pass.value or "", user["password_hash"]):
            state["user"] = user
            login_user.value = login_pass.value = ""
            login_error.value = ""
            enter_app()
        else:
            login_error.value = "Incorrect username or password."
            page.update()

    login_pass.on_submit = do_login
    login_user.on_submit = do_login

    def enter_app():
        staff = is_staff()
        current_pages[:] = [p for p in PAGES if staff or not p[4]]
        nav_bar.destinations = bar_dests(current_pages)
        nav_rail.destinations = rail_dests(current_pages)
        nav_bar.selected_index = nav_rail.selected_index = 0
        content_area.content = current_pages[0][3]
        add_book_card.visible = staff       # only staff can add books
        reserve_card.visible = staff        # only staff can create reservations
        welcome.value = f"Welcome, {state['user']['username']}"
        welcome_sub.value = f"Signed in as {state['user']['role']}"
        user_label.value = state["user"]["username"]
        role_label.value = state["user"]["role"].capitalize()
        status_box.visible = False
        r_date.value = date.today().isoformat()
        login_layout.visible = False
        app_layout.visible = True
        refresh_all()
        adapt()

    def logout():
        state["user"] = None
        app_layout.visible = False
        login_layout.visible = True
        page.update()

    login_card = card(ft.Column(
        [ft.Row([ft.Icon(ft.Icons.LOCAL_LIBRARY, color=PRIMARY, size=30),
                 ft.Text("Library sign in", size=24, weight=ft.FontWeight.BOLD, color=TEXT)], spacing=10),
         ft.Text("Sign in as an administrator, librarian, or member.", size=13, color=MUTED),
         login_user, login_pass, login_error,
         button("Sign in", ft.Icons.LOGIN, do_login),
         ft.Text("Demo admin: admin / admin123\nDemo librarian: librarian / lib123", size=12, color=MUTED)],
        spacing=12), padding=24)
    login_card.col = {"xs": 12, "sm": 9, "md": 6, "lg": 4}

    login_layout = ft.Column(
        [ft.ResponsiveRow([login_card], alignment=ft.MainAxisAlignment.CENTER)],
        expand=True, alignment=ft.MainAxisAlignment.CENTER,
        scroll=ft.ScrollMode.AUTO,
    )

    # ---------- start ----------
    try:
        save(data)  # writes upgraded data / demo accounts on first run
    except Exception:
        pass
    page.add(ft.SafeArea(
        ft.Column([login_layout, app_layout], expand=True, spacing=0),
        expand=True))


if __name__ == "__main__":
    ft.run(main)
