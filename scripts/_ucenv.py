"""Identity/config keys and host paths for ocas-usercontext scripts.

Values live in the profile .env (outside this repo on purpose — this repo is
public). Scripts read keys here instead of hardcoding operator identity, the
profile path, or the host timezone.

  profile_root()  $HERMES_HOME if set, else the parent of the `skills/` dir this
                  skill is installed under, else ~/.hermes.
  get(KEY)        KEY from the environment, else from <profile>/.env.
  host_tz()       the host timezone, resolved at runtime. OCAS_TZ (an IANA name,
                  in the environment or the profile .env) overrides it.

This is an importable LIBRARY module, not an entry point: importing it has no
side effects (the .env is only opened when get() is called). It still honors
--help, because the D9 audit probes every executable in scripts/ and a
zero-output exit 0 reads as a missing guard rather than a library.

Usage:
  python _ucenv.py KEY [KEY ...]   print the resolved value of each key
  python _ucenv.py --help          this message

Prints the empty string for an unset key. Values are secrets-adjacent: this
CLI exists for debugging only, do not pipe its output into logs or context.
"""
import os
import sys

# D9: help guard before any path is resolved.
if "--help" in sys.argv or "-h" in sys.argv:
    print((__doc__ or "<no docstring>").strip())
    sys.exit(0)


def profile_root():
    """Return the active Hermes profile directory (see SKILL.md, Where things live)."""
    home = os.environ.get("HERMES_HOME")
    if home:
        return os.path.expanduser(home)
    d = os.path.dirname(os.path.abspath(__file__))
    while True:
        parent = os.path.dirname(d)
        if os.path.basename(d) == "skills":
            return parent
        if parent == d:
            break
        d = parent
    return os.path.expanduser("~/.hermes")


def env_file():
    """Path of the profile .env that holds identity keys."""
    return os.path.join(profile_root(), ".env")


def get(key, default=""):
    """Return key from the environment, else from the profile .env."""
    val = os.environ.get(key)
    if val:
        return val
    try:
        with open(env_file(), "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith(key + "="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return default


def host_tz():
    """Return the host timezone as a tzinfo, resolved at runtime.

    Order: OCAS_TZ (env or profile .env) -> TZ env var -> /etc/localtime
    symlink -> /etc/timezone -> the system's current UTC offset. An IANA zone
    is preferred because it applies the right DST offset for each target date;
    the last fallback is a fixed offset and is only correct away from a DST
    change.
    """
    override = get("OCAS_TZ")
    names = [override, os.environ.get("TZ", "").lstrip(":")]
    try:
        link = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in link:
            names.append(link.rsplit("zoneinfo/", 1)[1])
    except OSError:
        pass
    try:
        with open("/etc/timezone", "r", encoding="utf-8") as f:
            names.append(f.read().strip())
    except OSError:
        pass

    try:
        from zoneinfo import ZoneInfo
    except ImportError:
        ZoneInfo = None
    if ZoneInfo is not None:
        for name in names:
            if not name:
                continue
            try:
                return ZoneInfo(name)
            except Exception:
                if name == override:
                    print(f"OCAS_TZ={override!r} is not a known IANA zone; "
                          "falling back to the host timezone", file=sys.stderr)
    from datetime import datetime
    return datetime.now().astimezone().tzinfo


if __name__ == "__main__":
    for k in sys.argv[1:]:
        print(get(k))
