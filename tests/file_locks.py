"""Who waits for a file lock a test holds."""
import os
import subprocess

LOCKS = "/proc/locks"


def blocked_on(lock):
    """The pids waiting for the flock this process holds on this open file.

    macOS has no /proc/locks, so there it is every other process with the file open: jig's scripts open a lock
    file only to lock it on the next line."""
    if not os.path.exists(LOCKS):
        r = subprocess.run(["lsof", "-t", lock.name], capture_output=True, text=True)
        return {int(pid) for pid in r.stdout.split()} - {os.getpid()}
    inode = os.fstat(lock.fileno()).st_ino
    with open(LOCKS) as f:
        return {int(fields[5]) for fields in map(str.split, f)
                if fields[1] == "->" and fields[6].rsplit(":", 1)[1] == str(inode)}
