"""Show musical keys as Camelot wheel codes. Files keep normal key names."""
_MINOR = "Abm Ebm Bbm Fm Cm Gm Dm Am Em Bm F#m Dbm".split()
_MAJOR = "B F# Db Ab Eb Bb F C G D A E".split()
_SAME = {"G#": "Ab", "D#": "Eb", "A#": "Bb", "C#": "Db", "Gb": "F#", "Cb": "B"}
_TO = {k: f"{i}{side}" for side, keys in (("A", _MINOR), ("B", _MAJOR)) for i, k in enumerate(keys, 1)}

def to_camelot(key: str) -> str:
    k = (key or "").strip().replace("♯", "#").replace("♭", "b")
    minor = k.endswith("m"); root = k[:-1] if minor else k
    root = _SAME.get(root, root)
    if minor and root == "Db": name = "Dbm"
    elif minor and root == "F#": name = "F#m"
    else: name = root + ("m" if minor else "")
    return _TO.get(name, key)

def from_camelot(code: str) -> str:
    c = (code or "").strip().upper()
    return next((k for k, v in _TO.items() if v == c), code)

# Sampled from the owner's Serato library screenshots (Key column); not official Serato values.
_COLOURS = dict(zip(
    [f"{n}{s}" for n in range(1, 13) for s in "AB"],
    """65dd9a 3e8f65 88ff65 5cb845 baff52 80b936 ffe74d b6a032 f89a45 ac6b2e fa7442 ac502d
       f15953 a83e39 f754f0 ab39a7 ac6dff 764ab4 5690ff 3a63b3 5fd0ff 3e8fb5 6ff2f2 48a3a4""".split()))

def key_colour(key: str) -> str:
    """"#rrggbb" for a key, or "" if it isn't recognised."""
    c = _COLOURS.get(to_camelot(key).upper())
    return f"#{c}" if c else ""
