"""Local line icons, drawn at 4x resolution for antialiasing."""
from PIL import Image, ImageDraw, ImageTk
from design_tokens import ICON, GAP

PATHS = {
 'down':['4 6 8 10 12 6'], 'right':['6 4 10 8 6 12'], 'left':['10 4 6 8 10 12'],
 'panelL':['2 2 14 2 14 14 2 14 2 2','6 2 6 14','11 6 9 8 11 10'],
 'panelR':['2 2 14 2 14 14 2 14 2 2','10 2 10 14','5 6 7 8 5 10'],
 'folder':['1 4 1 13 15 13 15 5 8 5 6 3 1 3 1 5'],
 'file':['3 1 9 1 13 5 13 15 3 15 3 1','9 1 9 5 13 5','5 8 11 8','5 11 10 11'],
 'add':['2 8 14 8','8 2 8 14'], 'minus':['2 8 14 8'],
 'eye':['1 8 4 4 8 3 12 4 15 8 12 12 8 13 4 12 1 8'],
 'off':['1 2 15 15','3 6 1 8 4 12 8 13 10 13','6 3 8 3 12 4 15 8 13 11'],
 'copy':['6 6 14 6 14 14 6 14 6 6','4 10 2 10 2 2 10 2 10 4'],
 'edit':['2 14 3 10 12 1 15 4 6 13 2 14','10 3 13 6'],
 'delete':['2 4 14 4','6 4 6 2 10 2 10 4','4 5 5 14 11 14 12 5','8 6 8 12'],
 'locate':['8 0 8 5','8 11 8 16','0 8 5 8','11 8 16 8'],
 'quote':['2 4 6 4 6 9 3 12','2 4 2 8 6 8','10 4 14 4 14 9 11 12','10 4 10 8 14 8']
}
def icon(root, name, color, active=False, gap=0):
    key = name,color,active,gap
    if key not in root.icons:
        im = Image.new('RGBA', (64,64))
        d = ImageDraw.Draw(im)
        for path in PATHS[name]:
            d.line([int(n)*4 for n in path.split()], fill=color,width=6,joint='curve')
        if name in ('eye','locate'):
            k = 22 if name=='eye' else 11
            d.ellipse((k,k,64-k,64-k),outline=color,width=6)
        if active:
            im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        size = root.px(ICON)
        out = Image.new('RGBA',(size+root.px(gap), size))
        out.paste(im.resize((size,size),Image.Resampling.LANCZOS))
        root.icons[key] = ImageTk.PhotoImage(out,master=root)
    return root.icons[key]
