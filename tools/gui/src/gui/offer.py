"""The question before a translation (get Ollama, or translate offline now) and the note's link back to it."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from . import ollama, ollama_get, settings
from .settings import Translator

WIDTH = 440  # pixels the question's text wraps at


def ask(root: tk.Misc, again: bool = False) -> bool | None:
    """Before translating: True to get Ollama first, False to translate as things are, None to not translate.

    Asks only when Ollama cannot translate yet and offline was not chosen (`again`: the note's
    link, which asks even then); the answer is remembered.
    """
    choice = Translator.ASK if again else settings.translator()
    question = ollama.offer(ollama.quick_status(), choice, ollama.memory(), ollama_get.download_size())
    if question is None:
        return False
    answer = _dialog(root, question)
    if answer is None:
        return None
    settings.remember_translator(answer)
    return answer is Translator.OLLAMA


def _dialog(root: tk.Misc, question: ollama.Offer) -> Translator | None:
    """The question as a small modal window; None when it is closed without an answer."""
    win = tk.Toplevel(root)
    win.title("Better translations")
    win.resizable(False, False)
    win.transient(root.winfo_toplevel())
    frame = ttk.Frame(win, padding=16)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=question.text, wraplength=WIDTH, justify="left").pack(anchor="w")
    row = ttk.Frame(frame)
    row.pack(fill="x", pady=(16, 0))
    answer: list[Translator] = []

    def choose(choice: Translator) -> None:
        answer.append(choice)
        win.destroy()

    buttons = {choice: ttk.Button(row, text=text, command=lambda c=choice: choose(c))
               for choice, text in ((Translator.OLLAMA, "Get Ollama"),
                                    (Translator.OFFLINE, "Translate offline now"))}
    for button in buttons.values():
        button.pack(side="right", padx=(8, 0))
    buttons[question.default].configure(default="active")
    buttons[question.default].focus_set()
    win.bind("<Return>", lambda e: choose(question.default))
    win.bind("<Escape>", lambda e: win.destroy())
    win.update_idletasks()  # its size is known now: centre it over the window
    top = root.winfo_toplevel()
    x = top.winfo_rootx() + (top.winfo_width() - win.winfo_reqwidth()) // 2
    y = top.winfo_rooty() + (top.winfo_height() - win.winfo_reqheight()) // 3
    win.geometry(f"+{max(0, x)}+{max(0, y)}")
    win.grab_set()
    win.wait_window()
    return answer[0] if answer else None


def link(text: tk.Text, on_click: Callable[[], object]) -> None:
    """Make the note's "Better translations: get Ollama" a link that brings the question back."""
    start = text.search(ollama.LINK, "1.0", "end")
    if not start:
        return
    text.tag_add("ollama", start, f"{start}+{len(ollama.LINK)}c")
    text.tag_configure("ollama", foreground="#2a6fdb", underline=True)
    text.tag_bind("ollama", "<Button-1>", lambda e: on_click())
    text.tag_bind("ollama", "<Enter>", lambda e: text.configure(cursor="hand2"))
    text.tag_bind("ollama", "<Leave>", lambda e: text.configure(cursor=""))
