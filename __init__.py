from __future__ import annotations

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, StringProperty

from . import core, operators, preferences, ui

_KEYMAPS: list[tuple[bpy.types.KeyMap, bpy.types.KeyMapItem]] = []
_ALL_CLASSES = (*preferences.CLASSES, *operators.CLASSES)
_MSGBUS_OWNER = object()
_LAST_WORKSPACE_NAME = ""


def _apply_workspace_profile(force: bool = False) -> bool:
    global _LAST_WORKSPACE_NAME
    prefs = core.get_prefs()
    if prefs is None or not prefs.auto_switch_workspace or len(prefs.profiles) == 0:
        return False

    ws = getattr(bpy.context, "workspace", None)
    if ws is None:
        wm = getattr(bpy.context, "window_manager", None)
        if wm and wm.windows:
            ws = wm.windows[0].workspace
    if ws is None:
        return False

    ws_name = ws.name.strip()
    if not force and ws_name == _LAST_WORKSPACE_NAME:
        return False
    _LAST_WORKSPACE_NAME = ws_name

    for idx, profile in enumerate(prefs.profiles):
        if profile.workspace_name.strip().lower() == ws_name.lower():
            return operators.load_profile_by_index(prefs, idx, force=force) is not None
    return False


def _on_workspace_changed():
    _apply_workspace_profile(force=False)


def _subscribe_workspace_msgbus():
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    bpy.msgbus.subscribe_rna(
        key=(bpy.types.Window, "workspace"),
        owner=_MSGBUS_OWNER,
        args=(),
        notify=_on_workspace_changed,
    )


def _post_load_apply():
    prefs = core.get_prefs()
    if prefs is None:
        return None
    core.sync_rules_with_discovered_tabs(prefs)
    if _apply_workspace_profile(force=True):
        return None
    if prefs.auto_apply_on_startup and len(prefs.tab_rules) > 0:
        core.apply_rules(prefs, force=True)
    return None


@persistent
def _on_load_post(_dummy):
    global _LAST_WORKSPACE_NAME
    _LAST_WORKSPACE_NAME = ""
    _subscribe_workspace_msgbus()
    if bpy.app.timers.is_registered(_post_load_apply):
        bpy.app.timers.unregister(_post_load_apply)
    bpy.app.timers.register(_post_load_apply, first_interval=0.25)


def _startup_auto_apply():
    prefs = core.get_prefs()
    if prefs is None:
        return None
    core.sync_rules_with_discovered_tabs(prefs)
    if _apply_workspace_profile(force=True):
        return None
    if prefs.auto_apply_on_startup and len(prefs.tab_rules) > 0:
        core.apply_rules(prefs, force=True)
    return None


def _register_keymaps():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    kc = wm.keyconfigs.addon
    if kc is None:
        return
    km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
    kmi = km.keymap_items.new(
        "npanel_org.quick_launcher",
        type="N",
        value="PRESS",
        alt=True,
        shift=True,
    )
    _KEYMAPS.append((km, kmi))


def _unregister_keymaps():
    for km, kmi in _KEYMAPS:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _KEYMAPS.clear()


def register():
    global _LAST_WORKSPACE_NAME
    _LAST_WORKSPACE_NAME = ""
    for cls in _ALL_CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.WindowManager.npanel_org_search = StringProperty(
        name="Search",
        description="Filter N-Panel tabs and panels",
        default="",
        options={"TEXTEDIT_UPDATE"},
    )
    bpy.types.WindowManager.npanel_org_sidebar_search = StringProperty(
        name="Search Tabs",
        description="Filter N-Panel tabs in the Organizer sidebar",
        default="",
        options={"TEXTEDIT_UPDATE"},
    )
    bpy.types.WindowManager.npanel_org_show_builtin = BoolProperty(
        name="Show Built-in Tabs",
        description="Include Blender's built-in N-Panel tabs (Item, Tool, View, ...) in the Quick Launcher",
        default=False,
    )
    bpy.types.WindowManager.npanel_org_selected_tab = StringProperty(
        name="Selected Tab",
        description="Currently expanded tab in the Quick Launcher",
        default="",
    )
    bpy.types.WindowManager.npanel_org_launcher_edit = BoolProperty(
        name="Quick Curate Mode",
        description="Toggle Pin/Hide controls directly inside the Quick Launcher",
        default=False,
    )

    ui.register()
    _register_keymaps()
    _subscribe_workspace_msgbus()
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)

    prefs = core.get_prefs()
    delay = prefs.startup_delay if prefs is not None else 1.0
    if not bpy.app.timers.is_registered(_startup_auto_apply):
        bpy.app.timers.register(_startup_auto_apply, first_interval=delay)


def unregister():
    global _LAST_WORKSPACE_NAME
    _LAST_WORKSPACE_NAME = ""
    if bpy.app.timers.is_registered(_startup_auto_apply):
        bpy.app.timers.unregister(_startup_auto_apply)
    if bpy.app.timers.is_registered(_post_load_apply):
        bpy.app.timers.unregister(_post_load_apply)
    core.cancel_auto_apply()

    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)

    core.reset_all_panels()
    core.invalidate_panel_cache()
    _unregister_keymaps()
    ui.unregister()

    for prop_name in (
        "npanel_org_search",
        "npanel_org_sidebar_search",
        "npanel_org_show_builtin",
        "npanel_org_selected_tab",
        "npanel_org_launcher_edit",
    ):
        if hasattr(bpy.types.WindowManager, prop_name):
            delattr(bpy.types.WindowManager, prop_name)

    for cls in reversed(_ALL_CLASSES):
        bpy.utils.unregister_class(cls)
