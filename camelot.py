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
