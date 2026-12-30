"""AIStockBazar Uploader: pick a folder, Claude Code writes the details, the images go to the site.

Start it with StartUploader.bat. See README.md in this folder.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageOps, ImageTk

import core

LIVE = os.getenv("AISTOCK_SITE") or "https://aistockbazar3.onrender.com"  # the website filled in on the sign-in page
INK, MUTED, LINE, ACCENT, BG = "#171818", "#656766", "#dfdfde", "#ee422f", "#fafaf9"
MODELS = {"Opus (best)": "opus", "Sonnet (lighter on your plan)": "sonnet", "Haiku (lightest)": "haiku"}
COLOURS = {core.SENT: "#1d7a3e", core.DRAFT: "#7a4b00", core.NEEDS: "#7a4b00", core.FAILED: "#b42318", core.THERE: MUTED, core.COPY: MUTED}
SETUP_PAGE = "https://code.claude.com/docs/en/setup"
CHOOSE = "Let Claude choose"


def style(root: tk.Tk) -> None:
    root.configure(bg=BG)
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=BG, foreground=INK, font=("Segoe UI", 10), bordercolor=LINE)
    s.configure("Muted.TLabel", foreground=MUTED)
    s.configure("Head.TLabel", font=("Segoe UI Semibold", 17))
    s.configure("Error.TLabel", foreground="#b42318")
    s.configure("TButton", padding=(14, 7), background="#fff", relief="flat", borderwidth=1)
    s.map("TButton", background=[("disabled", "#f1efec"), ("active", "#f1efec")], foreground=[("disabled", "#9a9a97")])
    s.configure("Main.TButton", background=ACCENT, foreground="#fff", font=("Segoe UI Semibold", 10))
    s.map("Main.TButton", background=[("disabled", "#f1efec"), ("active", "#d83827")], foreground=[("disabled", "#9a9a97")])
    s.configure("TEntry", padding=6, fieldbackground="#fff")
    s.configure("TCombobox", padding=5, fieldbackground="#fff")
    s.map("TCombobox", fieldbackground=[("readonly", "#fff")])
    s.configure("Treeview", rowheight=28, background="#fff", fieldbackground="#fff", borderwidth=0)
    s.configure("Treeview.Heading", font=("Segoe UI Semibold", 9), padding=6, background="#f1efec", relief="flat")
    s.map("Treeview", background=[("selected", "#fde6e3")], foreground=[("selected", INK)])
    s.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#f1efec", borderwidth=0, thickness=6)


def tick(parent, text, variable) -> tk.Checkbutton:
    """A plain checkbox: the themed one marks "on" with a cross."""
    return tk.Checkbutton(parent, text=text, variable=variable, bg=BG, activebackground=BG, fg=INK, selectcolor="#fff",
                          font=("Segoe UI", 10), bd=0, highlightthickness=0)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.events: queue.Queue = queue.Queue()  # worker threads talk to the window only through this
        self.stop = threading.Event()
        self.busy = False
        self.site = None
        self.categories: list[dict] = []
        self.items: dict[str, core.Item] = {}
        self.rows: dict[int, str] = {}
        self.folder: Path | None = None
        self.claude_ok = False
        self.claude_login: threading.Event | None = None  # set while Claude Code's sign-in window is open
        self.memory = core.Memory()
        root.title("AIStockBazar Uploader")
        root.geometry("1180x760")
        root.minsize(940, 620)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.page = ttk.Frame(root)
        self.page.pack(fill="both", expand=True)
        saved = core.saved_sign_in()
        self.sign_in_page(saved["site"] if saved else LIVE)
        if saved:
            self.connect(saved["site"], saved["session"])
        root.after(100, self.listen)

    # --- background work ---

    def work(self, job, done, failed=None):
        def go():
            try:
                result = job()
            except Exception as e:  # noqa: BLE001 - every problem is shown in the window
                if not isinstance(e, (core.ApiError, core.ClaudeProblem, core.Stopped)):
                    logging.exception("Unexpected problem")
                self.events.put(lambda e=e: (failed or self.show_error)(e))
            else:
                self.events.put(lambda: done(result))
        threading.Thread(target=go, daemon=True).start()

    def listen(self):
        for _ in range(500):
            try:
                self.events.get_nowait()()
            except queue.Empty:
                break
        self.root.after(100, self.listen)

    def show_error(self, e):
        messagebox.showerror("AIStockBazar Uploader", str(e) or type(e).__name__)

    def close(self):
        if self.busy and not messagebox.askyesno("Stop and close?", "Images are still being worked on. Stop and close?\n\n"
                                                 "Next time, choose the same folder and it carries on."):
            return
        self.stop.set()
        if self.claude_login:
            self.claude_login.set()
        self.root.after(600 if self.busy else 0, self.root.destroy)

    def clear(self):
        for w in self.page.winfo_children():
            w.destroy()

    # --- sign in ---

    def sign_in_page(self, site: str):
        self.clear()
        box = ttk.Frame(self.page)
        box.place(relx=0.5, rely=0.45, anchor="center")
        ttk.Label(box, text="Sign in to your site", style="Head.TLabel").pack(anchor="w")
        ttk.Label(box, text="Use an owner or contributor account from Admin > Team.", style="Muted.TLabel").pack(anchor="w", pady=(2, 14))
        self.in_site, self.in_email, self.in_pass = tk.StringVar(value=site), tk.StringVar(), tk.StringVar()
        for label, var, hide in (("Website", self.in_site, ""), ("Email", self.in_email, ""), ("Password", self.in_pass, "•")):
            ttk.Label(box, text=label).pack(anchor="w")
            entry = ttk.Entry(box, textvariable=var, width=46, show=hide)
            entry.pack(fill="x", pady=(2, 10))
            entry.bind("<Return>", lambda _: self.sign_in())
        self.in_button = ttk.Button(box, text="Sign in", style="Main.TButton", command=self.sign_in)
        self.in_button.pack(fill="x", pady=(4, 8))
        self.in_note = ttk.Label(box, text="Your password is not saved. The sign-in is kept encrypted by Windows for 7 days.",
                                 style="Muted.TLabel", wraplength=340)
        self.in_note.pack(anchor="w")

    def sign_in(self):
        email, password = self.in_email.get().strip(), self.in_pass.get()
        if not email or not password:
            return self.sign_in_failed(core.ApiError(0, "Enter your email and password"))
        self.in_button.config(state="disabled")
        self.in_note.config(text="Signing in. A sleeping site can take a minute to wake up.", style="Muted.TLabel")

        def job():
            site = core.clean_site(self.in_site_value)
            return site, core.sign_in(site, email, password)

        self.in_site_value = self.in_site.get()
        self.work(job, lambda r: (core.save_sign_in(*r), self.connect(*r)), self.sign_in_failed)

    def sign_in_failed(self, e):
        self.in_button.config(state="normal")
        self.in_note.config(text=str(e), style="Error.TLabel")

    def connect(self, site: str, session: str):
        self.in_button.config(state="disabled")
        self.in_note.config(text=f"Connecting to {site}", style="Muted.TLabel")
        api = core.push.Site(site, session=session)

        def job():
            who = api.call("GET", "/api/admin/session", tries=3)
            if not who.get("ok"):
                core.forget_sign_in()
                raise core.ApiError(401, "Your sign-in has ended. Sign in again")
            return who, api.call("GET", "/api/categories")

        def done(result):
            who, self.categories = result
            self.site = api
            self.main_page((who.get("user") or {}).get("name") or who["role"])
            if self.folder and self.folder.is_dir():  # signed in again after the 7 days ran out
                self.open_folder(self.folder)

        self.work(job, done, self.sign_in_failed)

    def sign_out(self):
        if self.busy:
            return
        core.forget_sign_in()
        self.folder = None
        site, api = self.site.base, self.site
        self.sign_in_page(site)
        self.work(lambda: api.call("POST", "/api/auth/logout", tries=1), lambda _: None, lambda _: None)

    # --- the main page ---

    def main_page(self, who: str):
        self.clear()
        self.items, self.rows = {}, {}
        pad = ttk.Frame(self.page, padding=(24, 18))
        pad.pack(fill="both", expand=True)

        top = ttk.Frame(pad)
        top.pack(fill="x")
        ttk.Label(top, text="Upload images", style="Head.TLabel").pack(side="left")
        ttk.Button(top, text="Sign out", command=self.sign_out).pack(side="right")
        ttk.Label(top, text=f"{who} · {self.site.base.split('://')[1]}", style="Muted.TLabel").pack(side="right", padx=12)

        row = ttk.Frame(pad)
        row.pack(fill="x", pady=(12, 0))
        self.l_claude = ttk.Label(row, style="Muted.TLabel")
        self.l_claude.pack(side="left")
        self.b_claude = ttk.Button(row, command=self.claude_button)

        row = ttk.Frame(pad)
        row.pack(fill="x", pady=(12, 8))
        self.b_folder = ttk.Button(row, text="Choose folder", command=self.choose)
        self.b_folder.pack(side="left")
        self.l_folder = ttk.Label(row, text="A folder on this PC, or in Google Drive for desktop. Sub-folders are included.", style="Muted.TLabel")
        self.l_folder.pack(side="left", padx=12)

        form = ttk.Frame(pad)
        form.pack(fill="x")

        def kept(name, default):  # what was filled in before signing in again
            old = getattr(self, name, None)
            return default if old is None else old.get()

        self.v_note, self.v_price = tk.StringVar(value=kept("v_note", "")), tk.StringVar(value=kept("v_price", "999"))
        self.v_cat = tk.StringVar(value=kept("v_cat", CHOOSE))
        self.v_cat.trace_add("write", lambda *_: self.buttons())
        self.v_model = tk.StringVar(value=kept("v_model", next(iter(MODELS))))
        self.v_auto, self.v_publish = tk.BooleanVar(value=kept("v_auto", True)), tk.BooleanVar(value=kept("v_publish", True))
        names = [CHOOSE] + [c["name"] for c in self.categories]
        fields = (("What do you know about these images? Claude does not guess places or events", ttk.Entry(form, textvariable=self.v_note)),
                  ("Category", ttk.Combobox(form, textvariable=self.v_cat, values=names, state="readonly", width=18)),
                  ("Price (₹)", ttk.Entry(form, textvariable=self.v_price, width=8)),
                  ("Claude model", ttk.Combobox(form, textvariable=self.v_model, values=list(MODELS), state="readonly", width=27)))
        for n, (label, widget) in enumerate(fields):
            ttk.Label(form, text=label).grid(row=0, column=n, sticky="w", padx=(0 if n == 0 else 12, 0))
            widget.grid(row=1, column=n, sticky="ew", padx=(0 if n == 0 else 12, 0), pady=(2, 0))
        form.columnconfigure(0, weight=1)

        row = ttk.Frame(pad)
        row.pack(fill="x", pady=12)
        tick(row, text="Upload each image as soon as it is described", variable=self.v_auto).pack(side="left")
        tick(row, text="Publish (doubtful images and recognisable people stay drafts)", variable=self.v_publish).pack(side="left", padx=16)
        self.b_stop = ttk.Button(row, text="Stop", command=self.halt)
        self.b_stop.pack(side="right")
        self.b_start = ttk.Button(row, text="Start", style="Main.TButton", command=self.start)
        self.b_start.pack(side="right", padx=8)

        self.bar = ttk.Progressbar(pad, style="Horizontal.TProgressbar")
        self.bar.pack(fill="x")
        self.l_status = ttk.Label(pad, text="Choose a folder to begin.", style="Muted.TLabel")
        self.l_status.pack(fill="x", pady=(6, 8))

        split = ttk.Frame(pad)
        split.pack(fill="both", expand=True)
        side = ttk.Frame(split, width=250)
        side.pack(side="right", fill="y", padx=(16, 0))
        side.pack_propagate(False)
        self.picture = ttk.Label(side)
        self.picture.pack(anchor="w")
        self.l_side = ttk.Label(side, wraplength=245, justify="left", style="Muted.TLabel")
        self.l_side.pack(anchor="w", pady=8)
        self.b_edit = ttk.Button(side, text="Edit details", command=self.edit)
        self.b_again = ttk.Button(side, text="Let Claude read it again", command=self.read_again)

        cols = (("file", "File", 170), ("state", "Status", 140), ("title", "Title", 260), ("cat", "Category", 90), ("note", "To check", 200))
        self.tree = ttk.Treeview(split, columns=[c[0] for c in cols], show="headings", selectmode="browse")
        for key, label, width in cols:
            self.tree.heading(key, text=label, anchor="w")
            self.tree.column(key, width=width, anchor="w", stretch=key in ("title", "note"))
        for state, colour in COLOURS.items():
            self.tree.tag_configure(state, foreground=colour)
        scroll = ttk.Scrollbar(split, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.show_selected())
        self.tree.bind("<Double-1>", lambda _: self.edit())
        self.buttons()
        self.check_claude()

    # --- Claude Code's own sign-in ---

    def check_claude(self):
        if not self.l_claude.winfo_exists():
            return
        self.l_claude.config(text="Checking Claude Code", style="Muted.TLabel")
        self.b_claude.pack_forget()
        self.work(core.claude_account, self.show_claude, lambda e: self.show_claude(core.Account(False, str(e))))

    def show_claude(self, account):
        if not self.l_claude.winfo_exists():
            return
        self.claude_ok, self.claude_installed = account.ok, account.installed
        self.l_claude.config(text=account.text, style="Muted.TLabel" if account.ok else "Error.TLabel")
        self.b_claude.config(text="Change account" if account.ok else "Sign in to Claude" if account.installed else "How to install")
        self.b_claude.pack(side="left", padx=12)
        self.buttons()

    def claude_button(self):
        if self.claude_login:
            return self.claude_login.set()
        if not self.claude_installed:
            webbrowser.open(SETUP_PAGE)
            self.l_claude.config(text="After installing Claude Code, close this app and open it again", style="Muted.TLabel")
            return
        if self.claude_ok and not messagebox.askyesno("Change account?", "This changes the account Claude Code uses everywhere on "
                                                      "this PC, not only in this app. Continue?"):
            return
        self.claude_login = threading.Event()
        self.l_claude.config(text="Finish signing in to Claude in the browser and the black window that opened", style="Muted.TLabel")
        self.b_claude.config(text="Cancel")
        self.buttons()
        login = self.claude_login

        def over(account=None):
            self.claude_login = None
            if account:
                self.show_claude(account)
            else:
                self.check_claude()

        self.work(lambda: core.sign_in_claude(login), over, lambda _: over())

    def options(self) -> core.Options:
        price = self.v_price.get().strip()
        if not (price.isascii() and price.isdigit() and int(price) <= core.MAX_PRICE):
            raise ValueError("The price must be a whole number of rupees, up to 1 crore")
        slug = next((c["slug"] for c in self.categories if c["name"] == self.v_cat.get()), "")
        return core.Options(note=self.v_note.get(), category=slug, price=int(price), publish=self.v_publish.get(),
                            model=MODELS[self.v_model.get()], upload=self.v_auto.get())

    def runner(self, opts):
        return core.Runner(self.site, self.categories, self.memory, opts,
                           changed=lambda item: self.events.put(lambda: self.draw(item)),
                           say=lambda text: self.events.put(lambda: self.say(text)), stop=self.stop)

    def left(self) -> list[core.Item]:
        done = (core.SENT, core.DRAFT, core.THERE, core.COPY)
        return [i for i in self.items.values() if i.sha and i.state not in done]

    def buttons(self):
        # Images still waiting for a category are not counted, unless one is now chosen for the batch.
        left = [i for i in self.left() if i.state != core.NEEDS or self.v_cat.get() != CHOOSE]
        self.b_folder.config(state="disabled" if self.busy else "normal")
        self.b_stop.config(state="normal" if self.busy else "disabled")
        described = left and all(i.details for i in left)
        ready = left and not self.busy and not self.claude_login and (described or self.claude_ok)
        self.b_start.config(state="normal" if ready else "disabled")
        self.b_claude.config(state="disabled" if self.busy else "normal")
        self.b_start.config(text=f"Upload {len(left)}" if described else f"Start {len(left)}" if left else "Start")

    def say(self, text: str):
        self.status = text
        self.count()

    def count(self):
        tally: dict[str, int] = {}
        for i in self.items.values():
            tally[i.state] = tally.get(i.state, 0) + 1
        parts = [f"{n} {state.lower()}" for state, n in tally.items()]
        self.l_status.config(text=" · ".join(([self.status] if self.status else []) + parts))
        over = sum(n for s, n in tally.items() if s in (core.SENT, core.DRAFT, core.THERE, core.COPY, core.FAILED))
        self.bar.config(maximum=max(1, len(self.items)), value=over)

    status = ""

    def choose(self):
        folder = filedialog.askdirectory(title="Choose the folder with your images")
        if folder:
            self.open_folder(Path(folder))

    def open_folder(self, folder: Path):
        self.folder = folder
        self.l_folder.config(text=str(folder))
        self.tree.delete(*self.tree.get_children())
        self.items, self.rows = {}, {}
        try:
            runner = self.runner(self.options())
        except ValueError as e:
            return self.show_error(e)
        self.begin("Looking through the folder")
        self.work(lambda: (runner.scan(folder, lambda _: None), runner.skipped), lambda r: self.scanned(*r), self.ended)

    def scanned(self, items, skipped=0):
        for n, item in enumerate(items):
            self.items[str(n)] = item
            self.rows[id(item)] = str(n)
            self.tree.insert("", "end", iid=str(n))
            self.draw(item)
        self.ended(None)
        if not items:
            self.say("No JPEG, PNG or WebP images in this folder")
        if skipped:
            messagebox.showinfo("Some files were left out", f"Left out: {skipped}. The site does not take their type, such as "
                                "HEIC (iPhone), TIFF, GIF or camera raw.\n\nSave them as JPEG and choose the folder again.")

    def start(self):
        try:
            opts = self.options()
        except ValueError as e:
            return self.show_error(e)
        left = [i for i in self.left() if i.state != core.NEEDS or opts.category]
        if left and all(i.details for i in left):
            opts.upload = True
        items, runner = list(self.items.values()), self.runner(opts)
        for i in items:  # a category chosen since the scan settles the ones that needed one
            if i.state in (core.NEEDS, core.READY):
                i.state = core.READY if runner.category(i) else core.NEEDS

        def job():
            if any(not i.details for i in left):  # the sign-in may have ended since the app was opened
                account = core.claude_account()
                if not account.ok:
                    raise core.ClaudeProblem(account.text)
            core.keep_awake(True)
            try:
                runner.run(items)
            finally:
                core.keep_awake(False)

        self.begin("Working")
        self.work(job, lambda _: self.ended(None), self.ended)

    def halt(self):
        self.stop.set()
        self.b_stop.config(state="disabled")
        self.say("Stopping after the uploads in progress")

    def begin(self, text):
        self.stop.clear()
        self.busy = True
        self.buttons()
        self.say(text)

    def ended(self, e):
        self.busy = False
        if isinstance(e, core.ApiError) and e.status == 401:
            e = core.ApiError(401, "Your sign-in to the site has ended. Sign in again and press Start: it carries on where it stopped")
        self.status = "Stopped. Press Start to carry on" if isinstance(e, core.Stopped) else str(e) if e else ""
        for item in self.items.values():
            self.draw(item, quiet=True)
        self.count()
        self.buttons()
        if e and not isinstance(e, core.Stopped):
            self.show_error(e)
            if isinstance(e, core.ApiError) and e.status == 401:
                core.forget_sign_in()
                self.sign_in_page(self.site.base)
            elif isinstance(e, core.ClaudeProblem):
                self.check_claude()

    def draw(self, item, quiet=False):
        iid = self.rows.get(id(item))
        if iid is None or not self.tree.winfo_exists():
            return
        d = item.details or {}
        slug = d.get("category", "")
        cat = next((c["name"] for c in self.categories if c["slug"] == slug), "")
        self.tree.item(iid, values=(item.path.name, item.state, d.get("title", ""), cat, item.note), tags=(item.state,))
        if not quiet:
            self.count()
            if self.tree.selection() == (iid,):
                self.show_selected()

    def selected(self):
        chosen = self.tree.selection()
        return self.items.get(chosen[0]) if chosen else None

    def can_edit(self, item) -> bool:
        return bool(item and item.sha and item.state in (core.READY, core.NEEDS, core.FAILED, core.WAITING))

    def show_selected(self):
        item = self.selected()
        if not item:
            return
        if getattr(self, "shown", None) is not item:
            self.shown = item
            try:
                with Image.open(item.path) as im:
                    im.draft("RGB", (500, 500))
                    im = ImageOps.exif_transpose(im)
                    im.thumbnail((245, 220))
                    self.photo = ImageTk.PhotoImage(im.convert("RGB"))
                self.picture.config(image=self.photo)
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                self.picture.config(image="")
        d = item.details
        lines = [item.path.name, item.code] if not d else [
            d["title"], d["description"], "Tags: " + ", ".join(d["tags"]), item.code,
            " · ".join(x for x in (d.get("location"), d.get("event")) if x), core.PERSON + "." if d["people"] else ""]
        self.l_side.config(text="\n\n".join(x for x in lines if x))
        self.b_edit.pack_forget()
        self.b_again.pack_forget()
        if self.can_edit(item):
            self.b_edit.pack(anchor="w")
            if item.details and not self.busy:
                self.b_again.pack(anchor="w", pady=8)

    def read_again(self):
        """For a changed note or model: forget the details, so the next Start asks Claude again."""
        item = self.selected()
        if self.busy or not self.can_edit(item):
            return
        self.memory.forget(item.sha)
        item.details, item.state, item.note = None, core.WAITING, ""
        self.draw(item)
        self.buttons()

    def edit(self):
        item = self.selected()
        if not self.can_edit(item) or (self.busy and item.state != core.NEEDS):
            return
        d = item.details or {"title": "", "description": "", "category": "", "tags": [], "moods": [], "kind": "photo",
                             "people": False, "issues": []}
        win = tk.Toplevel(self.root, bg=BG)
        win.title(item.path.name)
        win.transient(self.root)
        win.grab_set()
        f = ttk.Frame(win, padding=20)
        f.pack(fill="both", expand=True)
        title = tk.StringVar(value=d["title"])
        names = {c["name"]: c["slug"] for c in self.categories}
        slug = d["category"] or self.options_category()
        cat = tk.StringVar(value=next((n for n, s in names.items() if s == slug), ""))
        kind = tk.StringVar(value=d["kind"])
        moods = {m: tk.BooleanVar(value=m in d["moods"]) for m in core.MOODS}

        def text(height, value):
            t = tk.Text(f, height=height, width=62, wrap="word", font=("Segoe UI", 10), relief="solid", borderwidth=1,
                        highlightthickness=0, padx=6, pady=5)
            t.insert("1.0", value)
            return t

        place, event, person = tk.StringVar(value=d.get("location", "")), tk.StringVar(value=d.get("event", "")), tk.BooleanVar(value=d["people"])
        about, tags = text(3, d["description"]), text(4, ", ".join(d["tags"]))
        line = ttk.Frame(f)
        for m, var in moods.items():
            tick(line, text=m.title(), variable=var).pack(side="left", padx=(0, 12))
        for label, w in (("Title", ttk.Entry(f, textvariable=title)), ("Description", about), ("Tags, separated by commas", tags),
                         ("Category", ttk.Combobox(f, textvariable=cat, values=list(names), state="readonly")),
                         ("Type", ttk.Combobox(f, textvariable=kind, values=core.KINDS, state="readonly")),
                         ("Place, if you know it", ttk.Entry(f, textvariable=place)), ("Event, if you know it", ttk.Entry(f, textvariable=event)),
                         ("Moods", line)):
            ttk.Label(f, text=label).pack(anchor="w")
            w.pack(fill="x", pady=(2, 10))
        tick(f, text="Shows a recognisable person", variable=person).pack(anchor="w", pady=(0, 8))
        problem = ttk.Label(f, style="Error.TLabel")
        problem.pack(anchor="w")

        def save():
            name = " ".join(title.get().split())
            if not 3 <= len(name) <= 200:
                return problem.config(text="The title needs 3 to 200 characters")
            if not cat.get():
                return problem.config(text="Choose a category")
            item.details = {**d, "title": name, "description": " ".join(about.get("1.0", "end").split()), "category": names[cat.get()],
                            "tags": core.clean_tags([tags.get("1.0", "end")])[:50], "kind": kind.get(),
                            "moods": [m for m, v in moods.items() if v.get()], "people": person.get(),
                            "location": " ".join(place.get().split())[:120], "event": " ".join(event.get().split())[:120], "edited": True}
            self.memory.keep(item.sha, item.details)
            item.state, item.note = core.READY, ""
            win.destroy()
            self.draw(item)
            self.buttons()

        ttk.Button(f, text="Save", style="Main.TButton", command=save).pack(anchor="e")

    def options_category(self) -> str:
        return next((c["slug"] for c in self.categories if c["name"] == self.v_cat.get()), "")


def main():
    if os.name == "nt":
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    core.APP_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=core.APP_DIR / "problems.log", encoding="utf-8", format="%(asctime)s %(message)s")
    root = tk.Tk()
    root.report_callback_exception = lambda *e: logging.error("Unexpected problem", exc_info=e)
    if not core.only_one():
        root.withdraw()
        messagebox.showinfo("AIStockBazar Uploader", "The uploader is already open.")
        return
    style(root)
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
