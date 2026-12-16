from types import SimpleNamespace

BLUE, WHITE, BLACK = '#2563EB', '#FFFFFF', '#050816'
DANGER, ALERT = '#DC2626', '#FEE2E2'
MARK, EDGE, POP_INK, POP, POP_EDGE = '#f4cf77','#927036','#30251a','#fff5d9','#a68044'
SHADOW = (15,23,42,20)
TINT = (59,130,246,41)
SOFT = '#60A5FA'
FONT = 'Microsoft YaHei UI'
BODY, HEAD, BRAND, SMALL = (FONT,10),(FONT,11,'bold'),(FONT,15,'bold'),(FONT,9)
BOLD = (FONT,10,'bold')
NUM = ('Consolas',10)
GAP, PAD, RADIUS, CARD_RADIUS, HEIGHT, ICON, INDENT, ROW = 6, 8, 6, 8, 30, 16, 14, 30
def theme(dark):
    def pair(light, night):
        return night if dark else light
    return SimpleNamespace(
        bar=pair('#F7F8FA','#1E222A'), canvas=pair('#EAEFF5','#14181F'),
        card=pair(WHITE,'#252B35'), ink=pair('#0F172A','#E2E8F0'),
        muted=pair('#475569','#A8B6CB'), border=pair('#E2E8F0','#343C48'),
        hover=pair('#E9EDF3','#343E50'), selected=pair('#EBF2FF','#20365A'),
        thumb=pair('#CDD5DF','#475569'), over=pair('#94A3B8','#7587A2'),
        danger=pair(DANGER,'#F87171'), accent=pair(BLUE,SOFT))

PURE_BLACK = '#000000'
MATH_FONT = ('Cambria Math',14)
# Shared spacing scale in logical pixels for ttk layouts.
HAIRLINE, MICRO, TIGHT, XS, COMPACT = 1, 2, 3, 4, 5
INSET, MEDIUM, CONTROL, SECTION, GUTTER, LARGE, XL = 7, 9, 10, 12, 14, 16, 20

NIGHT_PAPER = (34, 40, 50)
NIGHT_INK = (222, 227, 235)
PAGE_GAP = 20
PAGE_CACHE_BYTES = 112 * 1024 * 1024
TITLE_DELAY = 450
TITLE_SPEED = 52
