from pathlib import Path


def main():
    path = Path("example.txt")
    with path.open("x") as created:
        created.write("example")
    with path.open(encoding="utf-8") as source:
        text = source.read()
    with path.open("w") as updated:
        updated.write(text.upper())
