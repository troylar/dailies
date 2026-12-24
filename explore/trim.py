import re, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
for part in re.split(r"={70}\n", text)[1:]:
    if "Private keys require POSIX" in part or "'getuid'" in part or "No module named 'termios'" in part or "No module named 'fcntl'" in part:
        continue
    print("@@", "\n".join(part.splitlines()[:1] + part.splitlines()[-16:])[:2200])
