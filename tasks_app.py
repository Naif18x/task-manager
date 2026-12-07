import calendar
import io
import json
import math
import os
import struct
import sys
import threading
import wave
from datetime import date, datetime

import customtkinter as ctk

try:
    import winsound  # موجودة تلقائياً على ويندوز
except ImportError:
    winsound = None

BASE_DIR = os.path.dirname(
    sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__)
)
CUSTOM_SOUND = os.path.join(BASE_DIR, "done.wav")  # لو حطيت ملف صوت بهذا الاسم يستخدمه

# المهام والإعدادات تنحفظ في مكان ثابت (AppData)
DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "TaskManager")
os.makedirs(DATA_DIR, exist_ok=True)
DATA_FILE = os.path.join(DATA_DIR, "tasks.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")

# ======================================================================
# التصميم: Slate + Teal (نفس ألوان لوحة الـ PDF)
# كل الألوان والخطوط هنا. غيّر القيم وشكل البرنامج كله يتغير.
# ======================================================================
THEME = {
    "mode": "light",             # "dark" أو "light"
    "bg": "#d5dce6",             # خلفية النافذة (رمادي سليت أغمق)
    "card": "#e8edf3",           # خلفية بطاقة المهمة
    "input": "#c3ccd9",          # خلفية الحقول
    "accent": "#0b838e",         # Teal (185 85% 30%)
    "accent_hover": "#0a6d76",
    "text": "#0f1729",           # Slate (222 47% 11%)
    "muted": "#475569",
    "danger": "#dc2626",
    "danger_soft": "#f3c9c9",    # خلفية زر الحذف عند التمرير
    "warning": "#b45309",
    "radius": 10,
    "font": "Segoe UI",
}

PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}
PRIORITY_COLORS = {"high": "#dc2626", "medium": "#d4a72c", "low": "#2563eb"}
LEGACY_PRIORITY = {"عالية": "high", "متوسطة": "medium", "منخفضة": "low"}

STRINGS = {
    "ar": {
        "title": "مدير المهام",
        "placeholder": "اكتب مهمة جديدة...",
        "add": "إضافة",
        "priority": "الأولوية:",
        "due": "الموعد (اختياري):",
        "pick_date": "اختر تاريخ",
        "ok": "تأكيد",
        "next_week": "بعد أسبوع",
        "months": ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
                   "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"],
        "p_high": "عالية",
        "p_medium": "متوسطة",
        "p_low": "منخفضة",
        "clear": "مسح المهام المنجزة",
        "counter": "المنجز: {done} من {total}",
        "overdue": "متأخرة {n} يوم",
        "today": "اليوم",
        "tomorrow": "غداً",
        "b_overdue": "{n} مهمة متأخرة",
        "b_today": "{n} موعدها اليوم",
        "join": " و ",
        "edit_title": "تعديل المهمة",
        "edit_text": "النص الحالي: {old}\nاكتب النص الجديد:",
        "lang_btn": "English",
    },
    "en": {
        "title": "Task Manager",
        "placeholder": "Write a new task...",
        "add": "Add",
        "priority": "Priority:",
        "due": "Due date (optional):",
        "pick_date": "Pick a date",
        "ok": "OK",
        "next_week": "In a week",
        "months": ["January", "February", "March", "April", "May", "June",
                   "July", "August", "September", "October", "November", "December"],
        "p_high": "High",
        "p_medium": "Medium",
        "p_low": "Low",
        "clear": "Clear completed",
        "counter": "Done: {done} of {total}",
        "overdue": "{n}d overdue",
        "today": "Today",
        "tomorrow": "Tomorrow",
        "b_overdue": "{n} overdue",
        "b_today": "{n} due today",
        "join": " · ",
        "edit_title": "Edit task",
        "edit_text": "Current text: {old}\nEnter the new text:",
        "lang_btn": "عربي",
    },
}


# ---------------------------------------------------------------- الصوت
def make_chime() -> bytes:
    """يولّد صوت إنجاز (نغمات صاعدة) بدون الحاجة لأي ملف."""
    rate = 44100
    notes = [(523.25, 0.12), (659.25, 0.12), (783.99, 0.12), (1046.50, 0.40)]
    frames = bytearray()
    for freq, dur in notes:
        n = int(rate * dur)
        for i in range(n):
            attack = min(1.0, i / 200)
            decay = (1 - i / n) ** 1.5
            value = int(32767 * 0.4 * attack * decay * math.sin(2 * math.pi * freq * i / rate))
            frames += struct.pack("<h", value)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return buf.getvalue()


CHIME = make_chime()


def play_done_sound():
    if winsound is None:
        return

    def _play():
        try:
            if os.path.exists(CUSTOM_SOUND):
                winsound.PlaySound(CUSTOM_SOUND, winsound.SND_FILENAME)
            else:
                winsound.PlaySound(CHIME, winsound.SND_MEMORY)
        except Exception as e:
            print("Sound error:", e)

    threading.Thread(target=_play, daemon=True).start()


def play_alert_sound():
    if winsound is not None:
        try:
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception as e:
            print("Sound error:", e)


# ---------------------------------------------------------------- أدوات
def parse_date(text):
    try:
        return datetime.strptime(text.strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        return None


def load_settings():
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_settings(settings):
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- التطبيق
class TaskApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode(THEME["mode"])

        self.settings = load_settings()
        self.lang = self.settings.get("lang", "ar")
        if self.lang not in STRINGS:
            self.lang = "ar"

        self.geometry("580x720")
        self.minsize(500, 500)

        self.tasks = self.load_tasks()
        self.today = date.today()
        self.due_value = ""  # التاريخ المختار (yyyy-mm-dd) أو فاضي

        self.build_ui()
        self.notify_startup()
        self.after(60_000, self.midnight_check)

    # ---------- مساعدات ----------
    def t(self, key, **kw):
        return STRINGS[self.lang][key].format(**kw)

    def font(self, size=14, weight="normal", **kw):
        return ctk.CTkFont(family=THEME["font"], size=size, weight=weight, **kw)

    def due_info(self, due_str):
        d = parse_date(due_str)
        if d is None:
            return "", THEME["muted"]
        days = (d - date.today()).days
        if days < 0:
            return self.t("overdue", n=abs(days)), THEME["danger"]
        if days == 0:
            return self.t("today"), THEME["warning"]
        if days == 1:
            return self.t("tomorrow"), THEME["muted"]
        return d.isoformat(), THEME["muted"]

    # ---------- بناء الواجهة ----------
    def build_ui(self, keep=None):
        keep = keep or {}
        for w in self.winfo_children():
            w.destroy()

        rtl = self.lang == "ar"
        start, end = ("right", "left") if rtl else ("left", "right")
        justify = "right" if rtl else "left"
        anchor = "e" if rtl else "w"

        self.title(self.t("title"))
        self.configure(fg_color=THEME["bg"])

        # --- الشريط العلوي: العنوان + زر اللغة ---
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=18, pady=(16, 6))
        ctk.CTkLabel(
            header, text=self.t("title"), font=self.font(24, "bold"), text_color=THEME["text"]
        ).pack(side=start)
        ctk.CTkButton(
            header, text=self.t("lang_btn"), width=80, height=30, font=self.font(13),
            fg_color=THEME["card"], hover_color=THEME["input"], text_color=THEME["text"],
            corner_radius=THEME["radius"], command=self.toggle_language,
        ).pack(side=end)

        # --- صف الإضافة ---
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(8, 6))

        ctk.CTkButton(
            top, text=self.t("add"), width=90, height=40, font=self.font(14, "bold"),
            fg_color=THEME["accent"], hover_color=THEME["accent_hover"],
            text_color="white", corner_radius=THEME["radius"], command=self.add_task,
        ).pack(side=end)
        self.entry = ctk.CTkEntry(
            top, placeholder_text=self.t("placeholder"), height=40, justify=justify,
            font=self.font(14), fg_color=THEME["input"], border_width=0,
            text_color=THEME["text"], corner_radius=THEME["radius"],
        )
        self.entry.pack(side=start, fill="x", expand=True, padx=(0, 8) if not rtl else (8, 0))
        self.entry.bind("<Return>", lambda e: self.add_task())

        # --- صف الخيارات: الأولوية والموعد ---
        opts = ctk.CTkFrame(self, fg_color="transparent")
        opts.pack(fill="x", padx=18, pady=(0, 6))

        ctk.CTkLabel(opts, text=self.t("priority"), font=self.font(13), text_color=THEME["muted"]).pack(side=start)
        self.priority_labels = {
            "high": self.t("p_high"), "medium": self.t("p_medium"), "low": self.t("p_low"),
        }
        self.priority_keys = {v: k for k, v in self.priority_labels.items()}
        self.priority_var = ctk.StringVar(value=self.priority_labels[keep.get("priority", "medium")])
        ctk.CTkOptionMenu(
            opts, values=list(self.priority_labels.values()), variable=self.priority_var,
            width=100, font=self.font(13), dropdown_font=self.font(13),
            fg_color=THEME["input"], button_color=THEME["input"], button_hover_color=THEME["card"],
            text_color=THEME["text"], corner_radius=THEME["radius"],
        ).pack(side=start, padx=(6, 16) if not rtl else (16, 6))

        ctk.CTkLabel(opts, text=self.t("due"), font=self.font(13), text_color=THEME["muted"]).pack(side=start)

        # زر التاريخ: يفتح تقويم بدل الكتابة اليدوية
        self.due_value = keep.get("date", "")
        self.date_btn = ctk.CTkButton(
            opts, text="", width=130, height=30, font=self.font(13),
            fg_color=THEME["input"], hover_color=THEME["card"], text_color=THEME["text"],
            corner_radius=THEME["radius"], command=self.pick_date,
        )
        self.date_btn.pack(side=start, padx=6)
        self.clear_date_btn = ctk.CTkButton(
            opts, text="✕", width=28, height=28, font=self.font(13),
            fg_color="transparent", hover_color=THEME["input"], text_color=THEME["muted"],
            command=self.clear_date,
        )
        self.clear_date_btn.pack(side=start)
        self.refresh_date_btn()

        # استرجاع اللي كان مكتوب قبل تبديل اللغة
        if keep.get("text"):
            self.entry.insert(0, keep["text"])

        # --- التنبيه والعداد ---
        self.banner = ctk.CTkLabel(
            self, text="", anchor=anchor, text_color=THEME["danger"], font=self.font(14, "bold")
        )
        self.banner.pack(fill="x", padx=22, pady=(6, 0))

        self.counter = ctk.CTkLabel(
            self, text="", anchor=anchor, text_color=THEME["muted"], font=self.font(13)
        )
        self.counter.pack(fill="x", padx=22)

        # --- القائمة ---
        self.list_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list_frame.pack(fill="both", expand=True, padx=12, pady=8)

        ctk.CTkButton(
            self, text=self.t("clear"), font=self.font(13), height=34,
            fg_color=THEME["card"], hover_color=THEME["input"], text_color=THEME["muted"],
            corner_radius=THEME["radius"], command=self.clear_done,
        ).pack(pady=(0, 16))

        self.render()

    def toggle_language(self):
        keep = {
            "text": self.entry.get(),
            "date": self.due_value,
            "priority": self.priority_keys.get(self.priority_var.get(), "medium"),
        }
        self.lang = "en" if self.lang == "ar" else "ar"
        self.settings["lang"] = self.lang
        save_settings(self.settings)
        self.build_ui(keep)

    # ---------- اختيار التاريخ ----------
    def refresh_date_btn(self):
        if self.due_value:
            self.date_btn.configure(text="📅 " + self.due_value, text_color=THEME["text"])
            self.clear_date_btn.configure(state="normal")
        else:
            self.date_btn.configure(text="📅 " + self.t("pick_date"), text_color=THEME["muted"])
            self.clear_date_btn.configure(state="disabled")

    def clear_date(self):
        self.due_value = ""
        self.refresh_date_btn()

    def pick_date(self):
        win = ctk.CTkToplevel(self)
        win.title(self.t("due"))
        win.geometry("360x240")
        win.resizable(False, False)
        win.configure(fg_color=THEME["bg"])
        win.transient(self)
        win.after(100, win.grab_set)

        rtl = self.lang == "ar"
        start = "right" if rtl else "left"
        months = STRINGS[self.lang]["months"]

        current = parse_date(self.due_value) or date.today()
        first_year = min(date.today().year - 10, current.year)
        last_year = max(date.today().year + 10, current.year)
        years = [str(y) for y in range(first_year, last_year + 1)]

        d_var = ctk.StringVar(value=str(current.day))
        m_var = ctk.StringVar(value=months[current.month - 1])
        y_var = ctk.StringVar(value=str(current.year))

        def menu(parent, values, var, width, cmd=None):
            return ctk.CTkOptionMenu(
                parent, values=values, variable=var, width=width, height=34,
                font=self.font(14), dropdown_font=self.font(14),
                fg_color=THEME["input"], button_color=THEME["accent"],
                button_hover_color=THEME["accent_hover"], text_color=THEME["text"],
                dropdown_fg_color=THEME["card"], dropdown_text_color=THEME["text"],
                corner_radius=THEME["radius"], command=cmd,
            )

        def days_in(y, m):
            return calendar.monthrange(y, m)[1]

        def refresh_days(*_):
            y = int(y_var.get())
            m = months.index(m_var.get()) + 1
            n = days_in(y, m)
            day_menu.configure(values=[str(i) for i in range(1, n + 1)])
            if int(d_var.get()) > n:
                d_var.set(str(n))

        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(pady=(22, 10))
        day_menu = menu(row, [str(i) for i in range(1, 32)], d_var, 70)
        day_menu.pack(side=start, padx=4)
        menu(row, months, m_var, 120, refresh_days).pack(side=start, padx=4)
        menu(row, years, y_var, 90, refresh_days).pack(side=start, padx=4)
        refresh_days()

        def set_date(d):
            y_var.set(str(d.year))
            m_var.set(months[d.month - 1])
            refresh_days()
            d_var.set(str(d.day))

        quick = ctk.CTkFrame(win, fg_color="transparent")
        quick.pack(pady=6)
        for label, delta in (("today", 0), ("tomorrow", 1), ("next_week", 7)):
            ctk.CTkButton(
                quick, text=self.t(label), width=100, height=30, font=self.font(13),
                fg_color=THEME["card"], hover_color=THEME["input"], text_color=THEME["text"],
                corner_radius=THEME["radius"],
                command=lambda dl=delta: set_date(date.fromordinal(date.today().toordinal() + dl)),
            ).pack(side=start, padx=4)

        def confirm():
            y = int(y_var.get())
            m = months.index(m_var.get()) + 1
            d = min(int(d_var.get()), days_in(y, m))
            self.due_value = date(y, m, d).isoformat()
            self.refresh_date_btn()
            win.destroy()

        ctk.CTkButton(
            win, text=self.t("ok"), height=36, width=140, font=self.font(14, "bold"),
            fg_color=THEME["accent"], hover_color=THEME["accent_hover"],
            text_color="white", corner_radius=THEME["radius"], command=confirm,
        ).pack(pady=(14, 12))

    # ---------- التخزين ----------
    def load_tasks(self):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                tasks = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            return []
        # توافق مع النسخ القديمة
        for t in tasks:
            t.setdefault("done", False)
            t.setdefault("due", "")
            p = t.get("priority", "medium")
            p = LEGACY_PRIORITY.get(p, p)
            t["priority"] = p if p in PRIORITY_ORDER else "medium"
        return tasks

    def save_tasks(self):
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(self.tasks, f, ensure_ascii=False, indent=2)

    # ---------- العمليات ----------
    def add_task(self):
        text = self.entry.get().strip()
        if not text:
            return

        due = self.due_value  # صيغته دايماً صحيحة لأنها من التقويم

        self.tasks.append({
            "text": text,
            "done": False,
            "priority": self.priority_keys.get(self.priority_var.get(), "medium"),
            "due": due,
        })
        self.entry.delete(0, "end")
        self.clear_date()
        self.save_tasks()
        self.render()

    def toggle_task(self, index, var):
        done = bool(var.get())
        self.tasks[index]["done"] = done
        self.save_tasks()
        if done:
            play_done_sound()  # الصوت يشتغل بس لما تنجز المهمة
        self.render()

    def edit_task(self, index):
        old = self.tasks[index]["text"]
        dialog = ctk.CTkInputDialog(text=self.t("edit_text", old=old), title=self.t("edit_title"))
        new = dialog.get_input()
        if new and new.strip():
            self.tasks[index]["text"] = new.strip()
            self.save_tasks()
            self.render()

    def delete_task(self, index):
        del self.tasks[index]
        self.save_tasks()
        self.render()

    def clear_done(self):
        self.tasks = [t for t in self.tasks if not t["done"]]
        self.save_tasks()
        self.render()

    # ---------- التذكيرات ----------
    def counts_due(self):
        overdue = today_count = 0
        for t in self.tasks:
            if t["done"] or not t["due"]:
                continue
            d = parse_date(t["due"])
            if d is None:
                continue
            if d < date.today():
                overdue += 1
            elif d == date.today():
                today_count += 1
        return overdue, today_count

    def notify_startup(self):
        overdue, today_count = self.counts_due()
        if overdue or today_count:
            play_alert_sound()

    def midnight_check(self):
        # لو تغيّر اليوم والبرنامج شغّال، نحدّث القائمة والتنبيه
        if date.today() != self.today:
            self.today = date.today()
            self.render()
            self.notify_startup()
        self.after(60_000, self.midnight_check)

    # ---------- العرض ----------
    def sorted_indices(self):
        def key(i):
            t = self.tasks[i]
            return (t["done"], PRIORITY_ORDER.get(t["priority"], 1), t["due"] or "9999-12-31")
        return sorted(range(len(self.tasks)), key=key)

    def render(self):
        for child in self.list_frame.winfo_children():
            child.destroy()

        rtl = self.lang == "ar"
        start, end = ("right", "left") if rtl else ("left", "right")

        for i in self.sorted_indices():
            task = self.tasks[i]
            card = ctk.CTkFrame(self.list_frame, fg_color=THEME["card"], corner_radius=THEME["radius"])
            card.pack(fill="x", pady=4, padx=2)

            # جهة البداية: نقطة الأولوية + مربع الإنجاز
            dot_color = THEME["muted"] if task["done"] else PRIORITY_COLORS.get(task["priority"], THEME["muted"])
            ctk.CTkLabel(card, text="●", text_color=dot_color, width=18).pack(side=start, padx=(10, 0) if not rtl else (0, 10), pady=10)

            var = ctk.IntVar(value=1 if task["done"] else 0)
            ctk.CTkCheckBox(
                card,
                text=task["text"],
                variable=var,
                font=self.font(15, overstrike=task["done"]),
                text_color=THEME["muted"] if task["done"] else THEME["text"],
                fg_color=THEME["accent"],
                hover_color=THEME["accent_hover"],
                command=lambda idx=i, v=var: self.toggle_task(idx, v),
            ).pack(side=start, fill="x", expand=True, padx=6)

            # جهة النهاية: حذف + تعديل + الموعد
            ctk.CTkButton(
                card, text="✕", width=30, height=28, font=self.font(14),
                fg_color="transparent", hover_color=THEME["danger_soft"], text_color=THEME["muted"],
                command=lambda idx=i: self.delete_task(idx),
            ).pack(side=end, padx=(0, 6) if not rtl else (6, 0))
            ctk.CTkButton(
                card, text="✎", width=30, height=28, font=self.font(14),
                fg_color="transparent", hover_color=THEME["input"], text_color=THEME["muted"],
                command=lambda idx=i: self.edit_task(idx),
            ).pack(side=end)

            if task["due"]:
                label, color = self.due_info(task["due"])
                if task["done"]:
                    color = THEME["muted"]
                ctk.CTkLabel(card, text=label, text_color=color, font=self.font(12)).pack(side=end, padx=6)

        done_count = sum(1 for t in self.tasks if t["done"])
        self.counter.configure(text=self.t("counter", done=done_count, total=len(self.tasks)))

        overdue, today_count = self.counts_due()
        parts = []
        if overdue:
            parts.append(self.t("b_overdue", n=overdue))
        if today_count:
            parts.append(self.t("b_today", n=today_count))
        self.banner.configure(text=("⚠ " + self.t("join").join(parts)) if parts else "")


if __name__ == "__main__":
    TaskApp().mainloop()
