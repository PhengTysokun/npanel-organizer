from __future__ import annotations

import bpy

from . import core


def draw_view3d_header_button(self, context):
    prefs = core.get_prefs(context)
    if prefs is not None and not prefs.show_header_button:
        return
    layout = self.layout
    layout.operator(
        "npanel_org.quick_launcher",
        text="N-Tabs",
        icon="COLLAPSEMENU",
    )


class NPANEL_PT_organizer_main(bpy.types.Panel):
    bl_idname = "NPANEL_PT_organizer_main"
    bl_label = "N-Panel Organizer"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Organizer"

    @classmethod
    def poll(cls, context):
        prefs = core.get_prefs(context)
        if prefs is None:
            return True
        return bool(prefs.show_npanel_tab)

    def draw(self, context):
        layout = self.layout
        prefs = core.get_prefs(context)
        if prefs is None:
            layout.label(text="Preferences unavailable", icon="ERROR")
            return

        # Quick Launcher button
        top = layout.row(align=True)
        top.scale_y = 1.25
        top.operator(
            "npanel_org.quick_launcher",
            text="Quick Launcher (Alt+Shift+N)",
            icon="VIEWZOOM",
        )

        # Main actions
        actions = layout.row(align=True)
        actions.operator("npanel_org.scan_tabs", text="Scan", icon="FILE_REFRESH")
        actions.operator("npanel_org.apply_rules", text="Apply", icon="CHECKMARK")
        actions.operator("npanel_org.reset_all", text="Restore", icon="LOOP_BACK")

        # 1-Click Workflow Profiles
        pbox = layout.box()
        pbox.label(text="Workflow Profiles (Presets)", icon="PRESET")
        p_head = pbox.row(align=True)
        p_head.prop(prefs, "new_profile_name", text="", placeholder="Profile name (e.g. Modeling)")
        p_head.operator("npanel_org.profile_save", text="", icon="ADD")
        if len(prefs.profiles) > 0:
            p_head.operator("npanel_org.profile_delete", text="", icon="REMOVE")
            pgrid = pbox.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            for idx, profile in enumerate(prefs.profiles):
                ws_tag = f" [{profile.workspace_name}]" if profile.workspace_name.strip() else ""
                op = pgrid.operator(
                    "npanel_org.profile_load",
                    text=f"{profile.name}{ws_tag}",
                    icon="WORKSPACE" if ws_tag else "PRESET",
                    depress=(idx == prefs.active_profile_index),
                )
                op.profile_index = idx

            ws = getattr(context, "workspace", None)
            if ws is not None and 0 <= prefs.active_profile_index < len(prefs.profiles):
                active_prof = prefs.profiles[prefs.active_profile_index]
                is_linked = active_prof.workspace_name.strip().lower() == ws.name.lower()
                link_text = (
                    f"Unlink from '{ws.name}'"
                    if is_linked
                    else f"Auto-use '{active_prof.name}' in '{ws.name}'"
                )
                pbox.operator(
                    "npanel_org.profile_bind_workspace",
                    text=link_text,
                    icon="WORKSPACE",
                    depress=is_linked,
                )

        # Tab rules list with visible Search bar + Move Up / Move Down
        layout.label(text="Tabs (Pin / Hide / Order / Merge):", icon="OUTLINER")
        wm = context.window_manager
        srow = layout.row(align=True)
        srow.prop(wm, "npanel_org_sidebar_search", text="", icon="VIEWZOOM", placeholder="Search tabs...")
        if wm.npanel_org_sidebar_search:
            srow.operator("npanel_org.clear_sidebar_search", text="", icon="X")

        brow = layout.row(align=True)
        hide_op = brow.operator("npanel_org.batch_visibility", text="Hide Unpinned", icon="HIDE_ON")
        hide_op.action = "HIDE_UNPINNED"
        show_op = brow.operator("npanel_org.batch_visibility", text="Show All", icon="HIDE_OFF")
        show_op.action = "SHOW_ALL"
        brow.operator("npanel_org.sort_rules", text="", icon="SORTALPHA")

        list_row = layout.row(align=True)
        list_row.template_list(
            "NPANEL_UL_tab_rules",
            "npanel_sidebar",
            prefs,
            "tab_rules",
            prefs,
            "active_rule_index",
            rows=6,
        )
        mcol = list_row.column(align=True)
        up = mcol.operator("npanel_org.move_rule", text="", icon="TRIA_UP")
        up.direction = "UP"
        up.respect_filter = True
        down = mcol.operator("npanel_org.move_rule", text="", icon="TRIA_DOWN")
        down.direction = "DOWN"
        down.respect_filter = True

        # Selected tab details: Rename/Merge + 1-click Open popover
        sidebar_needle = wm.npanel_org_sidebar_search.strip().lower()
        if 0 <= prefs.active_rule_index < len(prefs.tab_rules):
            sel = prefs.tab_rules[prefs.active_rule_index]
            sel_matches_filter = (
                not sidebar_needle
                or sidebar_needle in sel.source_tab.lower()
                or sidebar_needle in sel.target_tab.lower()
            )
            if sel.is_present and sel_matches_filter:
                sbox = layout.box()
                rrow = sbox.row(align=True)
                rrow.enabled = not sel.hidden
                rrow.label(text="Merge/Rename:")
                rrow.prop(sel, "target_tab", text="", placeholder="Keep original")

                if not sel.hidden:
                    panels = [
                        cls
                        for cls in core.get_cached_panels_for_tab(
                            sel.source_tab,
                            protect_builtin=prefs.protect_builtin_tabs,
                        )
                        if core.is_panel_registered(cls)
                        and not core.is_panel_hidden(cls)
                        and core.panel_poll_ok(cls, context)
                    ]
                    if panels:
                        orow = sbox.column(align=True)
                        for cls in panels:
                            pid = core.get_panel_id(cls)
                            label = core.get_panel_label(cls)
                            orow.popover(panel=pid, text=f"Open: {label}")

        # Quick options
        col = layout.column(align=True)
        col.prop(prefs, "pin_mode", text="")
        if prefs.pin_mode == "PINNED_TAB":
            col.prop(prefs, "pinned_tab_name", text="Tab")

        foot = layout.row(align=True)
        foot.operator("npanel_org.export_config", text="Export", icon="EXPORT")
        foot.operator("npanel_org.import_config", text="Import", icon="IMPORT")
        foot.operator("npanel_org.clear_rules", text="", icon="TRASH")
        foot.operator("npanel_org.open_prefs", text="", icon="PREFERENCES")


CLASSES = (NPANEL_PT_organizer_main,)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_HT_header.append(draw_view3d_header_button)


def unregister():
    try:
        bpy.types.VIEW3D_HT_header.remove(draw_view3d_header_button)
    except ValueError:
        pass
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
