"""Local Tk wheel routing: no competing global Enter/Leave bindings."""
from tkinter import Canvas, TclError

WHEEL_EVENTS = ('<MouseWheel>', '<Button-4>', '<Button-5>')


def wheel_units(event):
    if getattr(event, 'num', None) == 4:
        return -1
    if getattr(event, 'num', None) == 5:
        return 1
    delta = getattr(event, 'delta', 0)
    if not delta:
        return 0
    return (-1 if delta > 0 else 1) * max(1, int(abs(delta) / 120))


def install_wheel_routing(root, rotation_canvases=()):
    """Run after widget bindings, before class/default/global bindings."""
    tag = 'ForzaLinuxWheel' + str(root)
    excluded = set(rotation_canvases)

    def route(event):
        units = wheel_units(event)
        current = event.widget
        try:
            while current is not None:
                if current in excluded:
                    return 'break'
                kind = current.winfo_class()
                if kind in ('Text', 'Listbox'):
                    current.yview_scroll(units, 'units')
                    return 'break'
                if isinstance(current, Canvas) and current.cget('yscrollcommand'):
                    current.yview_scroll(units, 'units')
                    return 'break'
                if kind in ('Scrollbar', 'TScrollbar') and current.cget('orient') == 'vertical':
                    for sibling in current.master.winfo_children():
                        if isinstance(sibling, Canvas) and sibling.cget('yscrollcommand'):
                            sibling.yview_scroll(units, 'units')
                            return 'break'
                current = getattr(current, 'master', None)
        except TclError:
            pass
        # Comboboxes/spinboxes never change values just because the page scrolls.
        return 'break'

    def attach(widget):
        tags = widget.bindtags()
        if tag not in tags:
            widget.bindtags((tags[0], tag, *tags[1:]))

    def scan(widget):
        attach(widget)
        for child in widget.winfo_children():
            scan(child)

    for sequence in WHEEL_EVENTS:
        root.bind_class(tag, sequence, route)
    root.bind('<Map>', lambda event: attach(event.widget), add='+')
    scan(root)
    return route
