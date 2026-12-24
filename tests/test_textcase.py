import textcase
import textcase as T
CASES = {"NEVER GONNA GIVE YOU UP": "Never Gonna Give You Up", "don't stop me now": "Don't Stop Me Now",
         "show me love (STONEBRIDGE remix)": "Show Me Love (Stonebridge Remix)", "DJ SNAKE feat. LIL JON": "DJ Snake Ft Lil Jon",
         "hip-hop hooray": "Hip-Hop Hooray", "Paul McCartney": "Paul McCartney", "the 90s anthem": "The 90s Anthem",
         "rocky ii theme": "Rocky II Theme", "ac/dc - back in black": "AC/DC - Back In Black",
         "jay-z vs. linkin park": "Jay-Z vs. Linkin Park", "feat. someone": "Ft Someone", "": ""}
def test_title_case():
    for a, b in CASES.items(): assert T.title_case(a) == b, a
def test_caps(): assert T.all_caps("Show Me Love (Remix)") == "SHOW ME LOVE (REMIX)"

def test_ft_and_initials():
    for before, after in {"drake ft. rihanna": "Drake Ft Rihanna", "A (feat B)": "A (Ft B)", "x ft.drake": "X Ft Drake",
                          "T.i": "T.I", "t.i. FT b.o.b": "T.I. Ft B.O.B", "t.i.'s song": "T.I.'s Song",
                          "will.i.am": "Will.i.am", "left feet": "Left Feet"}.items():
        assert textcase.title_case(before) == after
