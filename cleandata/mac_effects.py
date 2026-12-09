"""macOS only: frosted-glass (vibrancy) window background. Safe no-op elsewhere."""
from __future__ import annotations

import sys


def apply_vibrancy(widget) -> bool:
    """Put a light NSVisualEffectView behind the Qt content. Returns True on success."""
    if sys.platform != "darwin":
        return False
    try:
        import objc
        from AppKit import (NSAppearance, NSApplication, NSColor, NSVisualEffectView, NSWindowBelow)
        view = objc.objc_object(c_void_p=int(widget.winId()))
        win = view.window()
        if win is None:
            return False
        NSApplication.sharedApplication().setAppearance_(
            NSAppearance.appearanceNamed_("NSAppearanceNameAqua"))  # always the light look
        win.setTitleVisibility_(1)             # NSWindowTitleHidden: our own header is the title
        win.setTitlebarAppearsTransparent_(True)
        win.setOpaque_(False)
        win.setBackgroundColor_(NSColor.clearColor())
        frame_view = view.superview()
        effect = NSVisualEffectView.alloc().initWithFrame_(frame_view.bounds())
        effect.setAutoresizingMask_(2 | 16)  # width + height sizable
        effect.setMaterial_(7)               # NSVisualEffectMaterialSheet: light, soft
        effect.setBlendingMode_(0)           # behind window
        effect.setState_(1)                  # always active
        frame_view.addSubview_positioned_relativeTo_(effect, NSWindowBelow, view)
        return True
    except Exception:
        return False
