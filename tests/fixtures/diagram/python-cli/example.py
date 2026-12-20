import io


def main(command, path):
    if command == "init":
        initialize(path)
    else:
        update(path)


def initialize(path):
    with io.open(path, "w"):
        pass
    with open(path, "x"):
        pass


def update(path):
    write(path, "backup")
    path.write_text(path.read_text())


def write(source, destination):
    with open(source) as f, open(destination, "w") as out:
        out.write(f.read())


def unused():
    main("init", "ignored")


raise RuntimeError("Extraction must never execute the script")
