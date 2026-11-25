def find_window(nome="Balatro"):
    from Xlib import display

    d = display.Display()
    root = d.screen().root

    def find(window):
        try:
            if nome.lower() in (window.get_wm_name() or "").lower():
                return window
        except Exception:
            pass

        try:
            for child in window.query_tree().children:
                resultado = find(child)
                if resultado:
                    return resultado
        except Exception:
            pass

        return None

    window = find(root)

    if window is None:
        d.close()
        raise RuntimeError(f'Janela "{nome}" não encontrada')

    return d, window


def press(x, y, nome="Balatro"):
    """
    Envia ButtonPress/ButtonRelease diretamente à janela.
    Não move o cursor real.
    
    x/y são coordenadas relativas à janela do Balatro.
    """

    from Xlib import X, protocol

    d, window = find_window(nome)

    root = d.screen().root

    press = protocol.event.ButtonPress(
        time=X.CurrentTime,
        root=root,
        window=window,
        same_screen=1,
        child=X.NONE,
        root_x=0,
        root_y=0,
        event_x=int(x),
        event_y=int(y),
        state=0,
        detail=1
    )

    release = protocol.event.ButtonRelease(
        time=X.CurrentTime,
        root=root,
        window=window,
        same_screen=1,
        child=X.NONE,
        root_x=0,
        root_y=0,
        event_x=int(x),
        event_y=int(y),
        state=0,
        detail=1
    )

    window.send_event(
        press,
        propagate=True,
        event_mask=X.ButtonPressMask
    )

    window.send_event(
        release,
        propagate=True,
        event_mask=X.ButtonReleaseMask
    )

    d.sync()
    d.close()


def read_screen(image, *, reader=None, viewport=None):
    """Read a saved screenshot/RGB array without connecting to X11.

    Reuse a view.reader.ScreenReader instance via reader= for successive frames.
    viewport is an optional (x, y, width, height) crop in image pixels.
    """
    if reader is None:
        from .reader import ScreenReader
        reader = ScreenReader()
    return reader.read(image, viewport=viewport)


class InputInterrupted(RuntimeError):
    """Pointer or window changed before input; observe again before any click."""


class LiveWindow:
    """X11/XWayland capture and window-relative input, with held button events.

    XWarpPointer works on this XWayland session where XTEST MotionNotify was
    ignored. Coordinates are checked again on every action. No global hotkeys.
    """
    def __init__(self, name='Balatro'):
        self.display, self.window = find_window(name)
        self.size = self.geometry()

    def geometry(self):
        g = self.window.get_geometry()
        return g.width, g.height

    def capture(self):
        from Xlib import X
        from PIL import Image
        import numpy as np
        width, height = self.geometry()
        raw = self.window.get_image(0, 0, width, height, X.ZPixmap, 0xffffffff)
        return np.asarray(Image.frombytes('RGB', (width, height), raw.data, 'raw', 'BGRX'))

    def move(self, x, y, delay=.25):
        import time
        if self.geometry() != self.size:
            raise InputInterrupted('Game window resized; restart observation before clicking')
        if not (0 <= x < self.size[0] and 0 <= y < self.size[1]):
            raise ValueError('Click outside game window')
        self.window.warp_pointer(int(x), int(y))
        self.display.sync()
        time.sleep(delay)
        pointer = self.window.query_pointer()
        if abs(pointer.win_x-x) > 5 or abs(pointer.win_y-y) > 5:
            raise InputInterrupted(f'Pointer moved away from ({x:.0f}, {y:.0f}) to ({pointer.win_x}, {pointer.win_y}); no click sent')

    def click(self, x, y, button=1, settle=.4):
        from Xlib import X, protocol
        import time
        self.window.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.display.sync()
        self.move(x, y, delay=.4)
        root = self.display.screen().root
        # Wine's renderer child does not consume XTEST buttons consistently.
        # Send to the same top-level window that supplies the captured frame,
        # following this project's original press() protocol.
        for event, mask in ((protocol.event.ButtonPress, X.ButtonPressMask),
                            (protocol.event.ButtonRelease, X.ButtonReleaseMask)):
            self.window.send_event(event(time=X.CurrentTime, root=root,
                window=self.window, same_screen=1, child=X.NONE,
                root_x=0, root_y=0, event_x=int(x), event_y=int(y),
                state=0, detail=button), propagate=True, event_mask=mask)
        self.display.sync()
        time.sleep(settle)

    def point(self, x, y):
        """Scale a canonical 1366x768 location to the current game window."""
        return x*self.size[0]/1366, y*self.size[1]/768

    def neutral(self):
        self.move(*self.point(1300, 400))

    def close(self):
        self.display.close()
