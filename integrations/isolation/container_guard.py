"""Clean up one broker-owned Docker worker on abrupt Linux broker exit."""
import re
import subprocess
import sys


def guard(name, control):
    if not re.fullmatch(r"dashdom-[0-9a-f]{32}", name):
        raise ValueError("Expected a generated DashDOM worker name")
    if control.read(1) == b"":
        subprocess.run(["docker", "rm", "--force", "--volumes", name],
                       stdin=subprocess.DEVNULL, timeout=10, check=False)


if __name__ == "__main__":
    guard(sys.argv[1], sys.stdin.buffer)
