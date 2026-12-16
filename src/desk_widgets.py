import design_tokens as D
from PIL import Image, ImageDraw, ImageTk


def blend(first, second, weight):
    rgb = tuple(int(int(first[i:i+2], 16)*weight + int(second[i:i+2], 16)*(1-weight))
                for i in (1, 3, 5))
    return '#%02x%02x%02x' % rgb


DEFAULT_ACCENT = D.BLUE


def luminance(color):
    channels = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
    linear = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4
              for value in channels]
    return sum(value * weight for value, weight in zip(linear, (.2126, .7152, .0722)))


def contrast(a, b):
    low, high = sorted((luminance(a), luminance(b)))
    return (high + .05) / (low + .05)


def readable(color, backgrounds, toward, minimum=4.5):
    if all(contrast(color, background) >= minimum for background in backgrounds):
        return color
    lo, hi = 0., 1.
    for _ in range(12):
        fraction = (lo + hi) / 2
        candidate = blend(toward, color, fraction)
        if all(contrast(candidate, background) >= minimum for background in backgrounds):
            hi = fraction
        else:
            lo = fraction
    return blend(toward, color, hi)


def palette(dark, choice=DEFAULT_ACCENT):
    t=D.theme(dark)
    heading=readable(t.accent if choice==DEFAULT_ACCENT else choice,(t.bar,t.card),D.WHITE if dark else D.BLACK)
    return t.bar,t.card,t.card,t.ink,t.muted,t.border,heading,t.hover


def primary_colors(heading, dark):
    active = blend(D.WHITE if dark else D.BLACK, heading, .21)
    ink = max((D.PURE_BLACK, D.WHITE), key=lambda color: min(
        contrast(color, heading), contrast(color, active)))
    return active, ink


def rounded(size, inset, radius, fill):
    scale = 3
    width, height = size
    left, top, right, bottom = inset
    image = Image.new('RGBA', (width*scale, height*scale))
    ImageDraw.Draw(image).rounded_rectangle(
        (left*scale, top*scale, (width-right)*scale-1, (height-bottom)*scale-1),
        radius=radius*scale, fill=fill)
    return image.resize(size, Image.Resampling.LANCZOS)


def install_shapes(root, style, dark, surface, field, heading, hover):
    t=root.t
    rail,thumb,header=t.bar,t.thumb,t.bar
    primary_hover, _ = primary_colors(heading, dark)
    definitions = {
        'Button': ((17, 23), (0, 0, 0, 0), 7, header, hover, (8, 8, 8, 8), 'nswe'),
        'Primary': ((17, 23), (0, 0, 0, 0), D.RADIUS, heading, primary_hover, (8, 8, 8, 8), 'nswe'),
        'Secondary': ((17, 23), (0, 0, 0, 0), D.RADIUS, t.card, hover, (8, 8, 8, 8), 'nswe'),
        'Ghost': ((17,23),(0,0,0,0),D.RADIUS,t.bar,hover,(8,8,8,8),'nswe'),
        'Danger': ((17,23),(0,0,0,0),D.RADIUS,t.bar,D.ALERT,(8,8,8,8),'nswe'),
        'Toggle': ((17,23),(0,0,0,0),D.RADIUS,t.card,t.selected,(8,8,8,8),'nswe'),
        'Tab': ((17, 23), (0, 0, 0, 0), 6, blend(surface, field, .5), hover, (7, 7, 7, 7), 'nswe'),
        'VTrack': ((9, 18), (2, 2, 2, 2), 2, rail, rail, (0, 5, 0, 5), 'ns'),
        'HTrack': ((18, 9), (2, 2, 2, 2), 2, rail, rail, (5, 0, 5, 0), 'we'),
        'VThumb': ((9, 20), (2, 1, 2, 1), 2, thumb, t.over, (0, 5, 0, 5), 'ns'),
        'HThumb': ((20, 9), (1, 2, 1, 2), 2, thumb, t.over, (5, 0, 5, 0), 'we'),
        'VGrip': ((5, 28),(2,0,2,0),0,t.border,heading,(0,0,0,0),'ns'),
        'HGrip': ((28, 5),(0,2,0,2),0,t.border,heading,(0,0,0,0),'we'),
    }
    suffix = {'VTrack': 'V.trough', 'HTrack': 'H.trough',
              'VThumb': 'V.thumb', 'HThumb': 'H.thumb'}
    names = {key: f'PaperDesk.{suffix.get(key, key)}' for key in definitions}
    if not hasattr(root, 'desk_images'):
        root.desk_images = {}
    for key, (size, inset, radius, normal, active, border, sticky) in definitions.items():
        normal_image = Image.new('RGBA', size) if key == 'Tab' else rounded(size, inset, radius, normal)
        active_image = rounded(size, inset, radius, active)
        if key=='Tab':
            active_image=rounded(size,inset,radius,t.selected)
        if key in ('Secondary','Toggle'):
            base=rounded(size,inset,radius,t.border)
            base.alpha_composite(rounded(size,(1,1,1,1),radius-1,normal))
            normal_image=base
            if key=='Toggle':
                active_image=rounded(size,inset,radius,heading)
                active_image.alpha_composite(rounded(size,(1,1,1,1),radius-1,active))
        if key in ('VThumb','HThumb'):
            active_image=rounded(size,(0,0,0,0),radius,active)
        if key in root.desk_images:
            base, over = root.desk_images[key]
            base.paste(normal_image)
            over.paste(active_image)
            continue
        base = ImageTk.PhotoImage(normal_image, master=root)
        over = ImageTk.PhotoImage(active_image, master=root)
        root.desk_images[key] = (base, over)
        states = [('selected',over)] if key in ('Tab','Toggle') else [
            ('pressed', over), ('active', over), ('focus', over)]
        padding = (3, 1, 3, 1) if key in ('Button', 'Primary', 'Secondary', 'Tab') else (0, 0, 0, 0)
        style.element_create(names[key], 'image', base, *states, border=border, padding=padding, sticky=sticky)
    for key, widget in [('Button', 'TButton'), ('Primary', 'Accent.TButton'), ('Secondary', 'Secondary.TButton'),('Ghost','Ghost.TButton'),('Danger','Danger.TButton'),('Toggle','Toggle.TButton')]:
        style.layout(widget, [(names[key], {'sticky': 'nswe', 'children': [
            ('Button.padding', {'sticky': 'nswe', 'children': [('Button.label', {'sticky': 'nswe'})]})]})])
    style.layout('TNotebook.Tab', [(names['Tab'], {'sticky': 'nswe', 'children': [
        ('Notebook.padding', {'sticky': 'nswe', 'children': [('Notebook.label', {'sticky': 'nswe'})]})]})])
    style.layout('Toolbar.TMenubutton', [(names['Ghost'], {'sticky': 'nswe', 'children': [

        ('Menubutton.padding', {'sticky': 'nswe', 'children': [('Menubutton.label', {'sticky': 'nswe'})]})]})])
    for char, direction in [('V', 'Vertical'), ('H', 'Horizontal')]:
        style.layout(direction + '.TScrollbar', [(names[char + 'Track'], {
            'sticky': 'nswe', 'children': [(names[char + 'Thumb'], {'sticky': 'nswe'})]})])
    style.layout('Horizontal.Sash', [(names['HGrip'], {'sticky': 'we'})])
    style.layout('Vertical.Sash', [(names['VGrip'], {'sticky': 'ns'})])
    if not hasattr(root,'tree_arrows'):
        from ui_icons import icon
        import tkinter as tk
        root.tree_arrows=[tk.PhotoImage(master=root,width=D.ICON,height=D.ICON) for _ in range(3)]
        closed,opened,leaf=root.tree_arrows
        style.element_create('Library.indicator','image',closed,('user2',leaf),('user1',opened))
        style.layout('Treeview.Item',[('Treeitem.padding',{'sticky':'nswe','children':[
            ('Library.indicator',{'side':'left','sticky':''}),('Treeitem.image',{'side':'left','sticky':''}),
            ('Treeitem.text',{'side':'left','sticky':''})]})])
    from ui_icons import icon
    for dest,name in zip(root.tree_arrows,('right','down')):
        dest.blank()
        root.tk.call(str(dest),'copy',str(icon(root,name,t.muted)))
    style.configure('Sash', sashthickness=5, gripcount=0, background=surface)

    style.layout('Organize.TMenubutton',[(names['Secondary'],{'sticky':'nswe','children':[
        ('Menubutton.padding',{'sticky':'nswe','children':[('Menubutton.label',{'sticky':'nswe'})]})]})])
    import tkinter.font as font
    pad=max(1,(root.px(D.HEIGHT)-font.Font(root,font=D.BODY).metrics('linespace'))//2)
    for name in ('TButton','Toolbar.TMenubutton','Organize.TMenubutton'):
        style.configure(name,padding=(D.PAD,pad),width=0)
    style.map('TNotebook.Tab',foreground=[('selected',heading),('active',heading)])
    style.configure('Danger.TButton',foreground=t.danger)
    style.map('Danger.TButton',foreground=[('active',D.DANGER)])
    style.map('Toggle.TButton',foreground=[('selected',heading)])
