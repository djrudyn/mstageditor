"""Serato track colours: (name, value stored in the file, value shown in Serato's library).
From the Triseratops project's reverse-engineered table. Names are ours."""
_ROWS = """Magenta ff99ff 993399|Fuchsia ff99dd 993377|Rose ff99bb 993355|Red ff9999 993333|Orange ffbb99 995533
Amber ffdd99 997733|Yellow ffff99 999933|Olive ddff99 779933|Lime bbff99 559933|Green 99ff99 339933
Sea green 99ffbb 339955|Teal 99ffdd 339977|Cyan 99ffff 339999|Sky 99ddff 337799|Azure 99bbff 335599
Blue 9999ff 333399|Indigo bb99ff 553399|Purple dd99ff 773399|White (default) ffffff 333333|Grey bbbbbb 555555
Black 999999 090909"""
PALETTE = [(n, "#" + a, "#" + b) for n, a, b in (r.rsplit(" ", 2) for r in _ROWS.replace("\n", "|").split("|"))]
_BY_STORED = {a: (n, b) for n, a, b in PALETTE}

def describe(stored: str):
    """(name, colour to draw) for a stored value; anything unknown is shown as it is."""
    s = (stored or "").lower()
    return _BY_STORED.get(s, (s, s))
