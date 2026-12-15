from __future__ import annotations

import bpy
import rna_keymap_ui
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    StringProperty,
)


from . import core


def _on_rule_change(self, context):
    core.schedule_auto_apply()


def _on_view_toggle(self, context):
    core.tag_view3d_redraw()


class NPanelTabRule(bpy.types.PropertyGroup):
    source_tab: StringProperty(
        name="Original Tab",
        description="Original N-Panel tab (bl_category) name",
    )
    target_tab: StringProperty(
        name="Target Tab",
        description="Custom tab name to rename or merge into (leave blank to keep original)",
        default="",
        update=_on_rule_change,
    )
    hidden: BoolProperty(
        name="Hide Tab",
        description="Hide this tab from the 3D Viewport N-Panel",
        default=False,
        update=_on_rule_change,
    )
    pinned: BoolProperty(
        name="Pin Tab",
        description="Pin this tab to the top of the N-Panel and Quick Launcher",
        default=False,
        update=_on_rule_change,
    )
    panel_count: IntProperty(
        name="Panels",
        description="Number of top-level panels detected in this tab",
        default=0,
    )
    is_present: BoolProperty(
        name="Present",
        description="Whether this tab is currently loaded in Blender",
        default=True,
    )


class NPanelProfile(bpy.types.PropertyGroup):
    name: StringProperty(
        name="Profile Name",
        description="Name of this workflow preset (e.g. Modeling, Sim, Lighting)",
        default="Preset",
    )
    rules_json: StringProperty(
        name="Rules Snapshot",
        description="Serialized JSON snapshot of tab rules and pin settings",
        default="{}",
    )
    workspace_name: StringProperty(
        name="Workspace",
        description="Optional Blender Workspace name that automatically activates this profile (e.g. Modeling, Animation, Shading)",
        default="",
    )


class NPANEL_UL_tab_rules(bpy.types.UIList):
    bl_idname = "NPANEL_UL_tab_rules"

    @staticmethod
    def _inactive_suffix(item) -> str:
        """Label for rules that are not currently managed: protected built-ins vs unloaded addons."""
        if item.source_tab in core.get_builtin_tab_names():
            return "protected"
        return "unloaded"

    def draw_item(
        self,
        context,
        layout,
        data,
        item,
        icon,
        active_data,
        active_propname,
        index,
    ):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            row.enabled = item.is_present

            row.prop(
                item,
                "pinned",
                text="",
                icon="PINNED" if item.pinned else "UNPINNED",
                emboss=False,
            )
            row.prop(
                item,
                "hidden",
                text="",
                icon="HIDE_ON" if item.hidden else "HIDE_OFF",
                emboss=False,
            )

            if self.list_id == "npanel_sidebar":
                # Narrow N-panel: give full width to the tab name (rename box sits below the list)
                target = item.target_tab.strip()
                if not item.is_present:
                    label_text = f"{item.source_tab} ({self._inactive_suffix(item)})"
                elif target:
                    label_text = f"{item.source_tab}  \u2192  {target}"
                else:
                    label_text = f"{item.source_tab} ({item.panel_count})"
                row.label(text=label_text)
            else:
                split = row.split(factor=0.45, align=True)
                left = split.row(align=True)
                label_text = (
                    f"{item.source_tab} ({item.panel_count})"
                    if item.is_present
                    else f"{item.source_tab} ({self._inactive_suffix(item)})"
                )
                left.label(text=label_text)

                right = split.row(align=True)
                right.enabled = item.is_present and not item.hidden
                right.label(text="", icon="FORWARD")
                right.prop(item, "target_tab", text="", placeholder="Keep original")
        elif self.layout_type == "GRID":
            layout.alignment = "CENTER"
            layout.label(text=item.source_tab)

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        flt_flags = []
        flt_neworder = []

        if self.list_id == "npanel_sidebar":
            wm = getattr(context, "window_manager", None)
            query = getattr(wm, "npanel_org_sidebar_search", "") if wm else ""
        else:
            query = getattr(data, "tab_search", "")
        needle = (query or "").strip().lower() or self.filter_name.strip().lower()

        if needle:
            for item in items:
                match = needle in item.source_tab.lower() or needle in item.target_tab.lower()
                flt_flags.append(self.bitflag_filter_item if match else 0)

        return flt_flags, flt_neworder


class NPANEL_UL_profiles(bpy.types.UIList):
    bl_idname = "NPANEL_UL_profiles"

    def draw_item(
        self,
        context,
        layout,
        data,
        item,
        icon,
        active_data,
        active_propname,
        index,
    ):
        row = layout.row(align=True)
        row.prop(item, "name", text="", emboss=False, icon="PRESET")
        row.prop(item, "workspace_name", text="", icon="WORKSPACE", placeholder="Any workspace")
        op = row.operator("npanel_org.profile_load", text="Apply", icon="PLAY")
        op.profile_index = index


class NPanelOrganizerPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    auto_apply_on_startup: BoolProperty(
        name="Auto-Apply on Startup",
        description="Automatically apply your tab organization after Blender loads all addons",
        default=True,
    )
    startup_delay: FloatProperty(
        name="Startup Delay (s)",
        description="Seconds to wait after startup so third-party addons finish registering",
        default=1.0,
        min=0.1,
        max=10.0,
        precision=1,
    )
    protect_builtin_tabs: BoolProperty(
        name="Protect Built-in Tabs",
        description="Exclude Blender's built-in N-Panel tabs (Item, Tool, View, and any other core tabs) from being renamed or hidden",
        default=True,
        update=_on_rule_change,
    )
    pin_mode: EnumProperty(
        name="Pinned Tabs Behavior",
        description="How pinned tabs are displayed",
        items=[
            (
                "PIN_TO_TOP",
                "Move Pinned Tabs to Top of N-Panel",
                "Reorder N-Panel tabs so pinned tabs appear right at the top (below Blender's built-in tabs) and at the top of Quick Launcher",
            ),
            (
                "PINNED_TAB",
                "Merge Pinned into One Tab at Top",
                "Combine all pinned tabs into a single tab at the top of the N-Panel",
            ),
            (
                "LAUNCHER_ONLY",
                "Quick Launcher Favorites Only",
                "Show pinned tabs at the top of the Quick Launcher without moving them in the N-Panel",
            ),
        ],
        default="PIN_TO_TOP",
        update=_on_rule_change,
    )
    pinned_tab_name: StringProperty(
        name="Pinned Tab Name",
        description="Name of the combined N-Panel tab when using 'Merge Pinned into One Tab at Top'",
        default="Pinned",
        update=_on_rule_change,
    )
    show_header_button: BoolProperty(
        name="Show Quick Launcher Button in 3D View Header",
        description="Adds a small button to the 3D Viewport header to open the Quick Launcher",
        default=True,
        update=_on_view_toggle,
    )
    show_npanel_tab: BoolProperty(
        name="Show Organizer Tab in N-Panel",
        description="Show the N-Panel Organizer tab in the 3D Viewport sidebar",
        default=True,
        update=_on_view_toggle,
    )
    auto_switch_workspace: BoolProperty(
        name="Auto-Switch Profiles by Workspace",
        description="Automatically apply a Workflow Profile when switching to its linked Blender Workspace",
        default=True,
    )

    tab_rules: CollectionProperty(type=NPanelTabRule)
    active_rule_index: IntProperty(default=0)
    tab_search: StringProperty(
        name="Search Tabs",
        description="Filter the N-Panel tabs list in the preferences",
        default="",
        options={"TEXTEDIT_UPDATE"},
    )

    profiles: CollectionProperty(type=NPanelProfile)
    active_profile_index: IntProperty(default=0)
    new_profile_name: StringProperty(
        name="Profile Name",
        description="Name for saving the current tab layout as a 1-click Workflow Profile",
        default="",
    )

    def draw(self, context):
        layout = self.layout

        # Top action bar
        top = layout.row(align=True)
        top.scale_y = 1.25
        top.operator("npanel_org.scan_tabs", icon="FILE_REFRESH")
        top.operator("npanel_org.apply_rules", text="Apply", icon="CHECKMARK")
        top.operator("npanel_org.reset_all", icon="LOOP_BACK")

        # Main settings box
        box = layout.box()
        box.label(text="General Settings", icon="PREFERENCES")
        row = box.row(align=True)
        row.prop(self, "auto_apply_on_startup")
        if self.auto_apply_on_startup:
            row.prop(self, "startup_delay")

        row2 = box.row(align=True)
        row2.prop(self, "protect_builtin_tabs")
        row2.prop(self, "show_header_button")
        row2b = box.row(align=True)
        row2b.prop(self, "show_npanel_tab")
        row2b.prop(self, "auto_switch_workspace")

        row3 = box.row(align=True)
        row3.prop(self, "pin_mode")
        if self.pin_mode == "PINNED_TAB":
            row3.prop(self, "pinned_tab_name")

        # Keymap editor
        km_box = layout.box()
        km_box.label(text="Quick Launcher Shortcut", icon="KEYINGSET")
        wm = context.window_manager
        kc = wm.keyconfigs.user if wm else None
        km = kc.keymaps.get("3D View") if kc else None
        found_kmi = False
        if km is not None:
            for kmi in km.keymap_items:
                if kmi.idname == "npanel_org.quick_launcher":
                    rna_keymap_ui.draw_kmi([], kc, km, kmi, km_box, 0)
                    found_kmi = True
                    break
        if not found_kmi:
            km_box.label(text="Default shortcut: Alt+Shift+N (3D View)", icon="INFO")

        # Workflow Profiles box
        pbox = layout.box()
        pbox.label(text="Workflow Profiles (1-Click Presets)", icon="PRESET")
        prow = pbox.row(align=True)
        prow.prop(self, "new_profile_name", text="", placeholder="New profile name (e.g. Modeling)")
        prow.operator("npanel_org.profile_save", text="Save Current", icon="ADD")
        if len(self.profiles) > 0:
            list_row = pbox.row()
            list_row.template_list(
                "NPANEL_UL_profiles",
                "",
                self,
                "profiles",
                self,
                "active_profile_index",
                rows=3,
            )
            pcol = list_row.column(align=True)
            pcol.operator("npanel_org.profile_delete", text="", icon="REMOVE")

        # Tab rules list with Move Up / Move Down
        rules_box = layout.box()
        header = rules_box.row(align=True)
        header.label(text="N-Panel Tabs (Pin / Hide / Order / Merge)", icon="OUTLINER")
        hide_op = header.operator("npanel_org.batch_visibility", text="Hide Unpinned", icon="HIDE_ON")
        hide_op.action = "HIDE_UNPINNED"
        show_op = header.operator("npanel_org.batch_visibility", text="Show All", icon="HIDE_OFF")
        show_op.action = "SHOW_ALL"
        header.operator("npanel_org.sort_rules", text="Sort A–Z", icon="SORTALPHA")
        header.operator("npanel_org.clear_unloaded", text="Clean Unloaded", icon="BRUSH_DATA")
        header.operator("npanel_org.clear_rules", text="Clear All Rules", icon="TRASH")

        search_row = rules_box.row(align=True)
        search_row.prop(self, "tab_search", text="", icon="VIEWZOOM", placeholder="Search tabs...")
        if self.tab_search:
            search_row.operator("npanel_org.clear_tab_search", text="", icon="X")

        list_row = rules_box.row()
        list_row.template_list(
            "NPANEL_UL_tab_rules",
            "",
            self,
            "tab_rules",
            self,
            "active_rule_index",
            rows=8,
        )
        move_col = list_row.column(align=True)
        up = move_col.operator("npanel_org.move_rule", text="", icon="TRIA_UP")
        up.direction = "UP"
        up.respect_filter = True
        down = move_col.operator("npanel_org.move_rule", text="", icon="TRIA_DOWN")
        down.direction = "DOWN"
        down.respect_filter = True

        hint = rules_box.row()
        hint.label(
            text="Tip: Use ↑/↓ to set exact tab order. Give multiple tabs the same Target Tab to merge them.",
            icon="INFO",
        )

        # Config import/export
        io_row = layout.row(align=True)
        io_row.operator("npanel_org.export_config", icon="EXPORT")
        io_row.operator("npanel_org.import_config", icon="IMPORT")


CLASSES = (
    NPanelTabRule,
    NPanelProfile,
    NPANEL_UL_tab_rules,
    NPANEL_UL_profiles,
    NPanelOrganizerPreferences,
)
