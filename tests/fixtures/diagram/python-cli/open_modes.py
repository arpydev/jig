import pathlib
import webbrowser
from pathlib import Path


def main(conn, dialog):
    receivers(conn, dialog)
    binary()
    append()
    both()
    text()
    keyword()
    exclusive()


def receivers(conn, dialog):
    conn.open()
    dialog.open()
    webbrowser.open("r")


def binary():
    base = pathlib.Path("data")
    with (base / "a.bin").open("rb") as f:
        return f.read()


def append():
    log = pathlib.Path("data") / "log"
    with log.open("a") as f:
        f.write("line")


def both():
    with Path("x").open("w+") as f:
        f.write("x")


def text():
    with open("y", "wt") as f:
        f.write("y")


def keyword():
    with open("z", mode="wb") as f:
        f.write(b"z")


def exclusive():
    with open("q", "x+") as f:
        f.write("q")
