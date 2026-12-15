from __future__ import annotations

import json
from pathlib import Path

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from . import core


def _serialize_prefs_rules(prefs, include_profiles: bool = False) -> dict:
    data = {
        "version": 2,
        "protect_builtin_tabs": prefs.protect_builtin_tabs,
        "pin_mode": prefs.pin_mode,
        "pinned_tab_name": prefs.pinned_tab_name,
        "rules": [
            {
                "source_tab": r.source_tab,
                "target_tab": r.target_tab,
                "hidden": r.hidden,
                "pinned": r.pinned,
            }
            for r in prefs.tab_rules
        ],
    }
    if include_profiles:
        data["profiles"] = [
            {
                "name": p.name,
                "rules_json": p.rules_json,
                "workspace_name": p.workspace_name,
            }
            for p in prefs.profiles
        ]
    return data


def _apply_serialized_rules(prefs, data: dict, replace_order: bool = True) -> int:
    with core.suppress_auto_apply():
        if "protect_builtin_tabs" in data:
            prefs.protect_builtin_tabs = bool(data["protect_builtin_tabs"])
        if data.get("pin_mode") in {"PIN_TO_TOP", "LAUNCHER_ONLY", "PINNED_TAB"}:
            prefs.pin_mode = data["pin_mode"]
        if "pinned_tab_name" in data:
            prefs.pinned_tab_name = str(data["pinned_tab_name"])

        entries = data.get("rules", [])
        if not isinstance(entries, list):
            entries = []
        if replace_order:
            # Only wipe existing rules when the incoming data actually contains a rule list,
            # so malformed/foreign JSON can never erase the user's setup.
            if isinstance(data.get("rules"), list):
                prefs.tab_rules.clear()
            loaded = 0
            existing = {r.source_tab: r for r in prefs.tab_rules}
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                src = str(entry.get("source_tab", "")).strip()
                if not src:
                    continue
                rule = existing.get(src)
                if rule is None:
                    rule = prefs.tab_rules.add()
                    rule.source_tab = src
                    existing[src] = rule
                rule.target_tab = str(entry.get("target_tab", ""))
                rule.hidden = bool(entry.get("hidden", False))
                rule.pinned = bool(entry.get("pinned", False))
                loaded += 1
            prefs.active_rule_index = 0
        else:
            existing = {r.source_tab: r for r in prefs.tab_rules}
            loaded = 0
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                src = str(entry.get("source_tab", "")).strip()
                if not src:
                    continue
                rule = existing.get(src)
                if rule is None:
                    rule = prefs.tab_rules.add()
                    rule.source_tab = src
                    existing[src] = rule
                rule.target_tab = str(entry.get("target_tab", ""))
                rule.hidden = bool(entry.get("hidden", False))
                rule.pinned = bool(entry.get("pinned", False))
                loaded += 1

        profile_entries = data.get("profiles", [])
        if isinstance(profile_entries, list):
            existing_profiles = {p.name.lower(): p for p in prefs.profiles}
            for p_entry in profile_entries:
                if not isinstance(p_entry, dict):
                    continue
                p_name = str(p_entry.get("name", "")).strip()
                p_json = str(p_entry.get("rules_json", "{}"))
                if not p_name:
                    continue
                prof = existing_profiles.get(p_name.lower())
                if prof is None:
                    prof = prefs.profiles.add()
                    existing_profiles[p_name.lower()] = prof
                prof.name = p_name
                prof.rules_json = p_json
                prof.workspace_name = str(p_entry.get("workspace_name", ""))

        return loaded


class NPANEL_OT_scan_tabs(bpy.types.Operator):
    bl_idname = "npanel_org.scan_tabs"
    bl_label = "Scan N-Panel Tabs"
    bl_description = "Scan all currently registered 3D Viewport N-Panel tabs, update the rules list, and apply saved rules to newly detected tabs"
    bl_options = {"REGISTER"}

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None:
            self.report({"ERROR"}, "N-Panel Organizer preferences not found")
            return {"CANCELLED"}

        added, total = core.sync_rules_with_discovered_tabs(prefs)
        core.apply_rules(prefs)
        self.report({"INFO"}, f"Found {total} N-Panel tabs ({added} new) and applied saved rules")
        return {"FINISHED"}


class NPANEL_OT_apply_rules(bpy.types.Operator):
    bl_idname = "npanel_org.apply_rules"
    bl_label = "Apply Organization"
    bl_description = "Re-apply tab renames, merges, ordering, pinning, and visibility rules to the 3D Viewport N-Panel"
    bl_options = {"REGISTER"}

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None:
            self.report({"ERROR"}, "N-Panel Organizer preferences not found")
            return {"CANCELLED"}

        core.sync_rules_with_discovered_tabs(prefs)
        stats = core.apply_rules(prefs, force=True)
        msg = (
            f"Applied: {stats['moved']} moved, "
            f"{stats['hidden']} hidden, "
            f"{stats['restored']} restored"
        )
        if stats["errors"]:
            msg += f" ({stats['errors']} skipped)"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class NPANEL_OT_reset_all(bpy.types.Operator):
    bl_idname = "npanel_org.reset_all"
    bl_label = "Restore Live Tabs"
    bl_description = "Temporarily restore all N-Panel tabs to their original names and visibility (keeps your saved rules)"
    bl_options = {"REGISTER"}

    def execute(self, context):
        core.cancel_auto_apply()
        restored = core.reset_all_panels()
        self.report({"INFO"}, f"Restored {restored} live panel(s) to default (saved rules kept)")
        return {"FINISHED"}


class NPANEL_OT_clear_rules(bpy.types.Operator):
    bl_idname = "npanel_org.clear_rules"
    bl_label = "Clear All Rules?"
    bl_description = "Erase all saved tab rules and restore every N-Panel tab to default"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None:
            return {"CANCELLED"}

        core.cancel_auto_apply()
        count = len(prefs.tab_rules)
        prefs.tab_rules.clear()
        prefs.active_rule_index = 0
        core.reset_all_panels()
        core.sync_rules_with_discovered_tabs(prefs)
        self.report({"INFO"}, f"Cleared {count} rule(s) and restored defaults")
        return {"FINISHED"}


class NPANEL_OT_move_rule(bpy.types.Operator):
    bl_idname = "npanel_org.move_rule"
    bl_label = "Move Tab Rule"
    bl_description = "Move the selected tab up or down to control its vertical order in the N-Panel"
    bl_options = {"REGISTER"}

    direction: EnumProperty(
        items=[("UP", "Up", ""), ("DOWN", "Down", "")],
        default="UP",
    )
    respect_filter: BoolProperty(
        default=False,
        description="When a tab search filter is active, move past non-matching rows instead of swapping with hidden ones",
    )

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None or len(prefs.tab_rules) < 2:
            return {"CANCELLED"}

        idx = prefs.active_rule_index
        if not (0 <= idx < len(prefs.tab_rules)):
            return {"CANCELLED"}

        step = -1 if self.direction == "UP" else 1
        needle = ""
        if self.respect_filter:
            area_type = getattr(getattr(context, "area", None), "type", "")
            if area_type == "PREFERENCES":
                needle = getattr(prefs, "tab_search", "").strip().lower()
            else:
                wm = getattr(context, "window_manager", None)
                needle = getattr(wm, "npanel_org_sidebar_search", "").strip().lower() if wm else ""

        if needle:
            target = idx + step
            while 0 <= target < len(prefs.tab_rules):
                rule = prefs.tab_rules[target]
                if needle in rule.source_tab.lower() or needle in rule.target_tab.lower():
                    break
                target += step
        else:
            target = idx + step

        if 0 <= target < len(prefs.tab_rules):
            prefs.tab_rules.move(idx, target)
            prefs.active_rule_index = target
            core.schedule_auto_apply()
            return {"FINISHED"}
        return {"CANCELLED"}


class NPANEL_OT_batch_visibility(bpy.types.Operator):
    bl_idname = "npanel_org.batch_visibility"
    bl_label = "Batch Tab Visibility"
    bl_description = "Hide all unpinned tabs or unhide all tabs at once"
    bl_options = {"REGISTER"}

    action: EnumProperty(
        items=[
            ("HIDE_UNPINNED", "Hide Unpinned", "Hide every tab that is not pinned"),
            ("SHOW_ALL", "Show All", "Unhide all tabs"),
        ],
        default="HIDE_UNPINNED",
    )

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None or len(prefs.tab_rules) == 0:
            return {"CANCELLED"}

        changed = 0
        with core.suppress_auto_apply():
            if self.action == "HIDE_UNPINNED":
                for rule in prefs.tab_rules:
                    if rule.is_present and not rule.pinned and not rule.hidden:
                        rule.hidden = True
                        changed += 1
            elif self.action == "SHOW_ALL":
                for rule in prefs.tab_rules:
                    if rule.hidden:
                        rule.hidden = False
                        changed += 1

        core.apply_rules(prefs, force=True)
        verb = "Hid" if self.action == "HIDE_UNPINNED" else "Unhid"
        self.report({"INFO"}, f"{verb} {changed} tab(s)")
        return {"FINISHED"}


class NPANEL_OT_sort_rules(bpy.types.Operator):
    bl_idname = "npanel_org.sort_rules"
    bl_label = "Sort Tabs A–Z"
    bl_description = "Sort tabs alphabetically with Pinned tabs first and apply the exact order to the N-Panel"
    bl_options = {"REGISTER"}

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None or len(prefs.tab_rules) < 2:
            return {"CANCELLED"}

        active_source = ""
        if 0 <= prefs.active_rule_index < len(prefs.tab_rules):
            active_source = prefs.tab_rules[prefs.active_rule_index].source_tab

        snapshot = [
            (
                r.source_tab,
                r.target_tab,
                r.hidden,
                r.pinned,
                r.panel_count,
                r.is_present,
            )
            for r in prefs.tab_rules
        ]
        snapshot.sort(
            key=lambda item: (
                not item[5],  # present tabs first, unloaded at bottom
                not item[3],  # pinned tabs first
                (item[1].strip() or item[0]).lower(),
            )
        )

        with core.suppress_auto_apply():
            for rule, values in zip(prefs.tab_rules, snapshot):
                (
                    rule.source_tab,
                    rule.target_tab,
                    rule.hidden,
                    rule.pinned,
                    rule.panel_count,
                    rule.is_present,
                ) = values

        if active_source:
            for idx, rule in enumerate(prefs.tab_rules):
                if rule.source_tab == active_source:
                    prefs.active_rule_index = idx
                    break

        core.apply_rules(prefs, force=True)
        self.report({"INFO"}, "Sorted tabs A–Z (pinned first)")
        return {"FINISHED"}


class NPANEL_OT_clear_unloaded(bpy.types.Operator):
    bl_idname = "npanel_org.clear_unloaded"
    bl_label = "Clean Unloaded Tabs"
    bl_description = "Remove saved rules for tabs that are not currently loaded in Blender (protected built-in tabs are kept)"
    bl_options = {"REGISTER"}

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None:
            return {"CANCELLED"}

        removed = 0
        for idx in range(len(prefs.tab_rules) - 1, -1, -1):
            rule = prefs.tab_rules[idx]
            if rule.is_present:
                continue
            # A protected built-in tab still exists in Blender, it is just excluded from rules.
            if core.is_tab_loaded(rule.source_tab):
                continue
            prefs.tab_rules.remove(idx)
            removed += 1

        prefs.active_rule_index = min(prefs.active_rule_index, max(0, len(prefs.tab_rules) - 1))
        self.report({"INFO"}, f"Removed {removed} unloaded tab rule(s)")
        return {"FINISHED"}


class NPANEL_OT_profile_save(bpy.types.Operator):
    bl_idname = "npanel_org.profile_save"
    bl_label = "Save Workflow Profile"
    bl_description = "Save the current tab rules as a 1-click Workflow Profile"
    bl_options = {"REGISTER"}

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None:
            return {"CANCELLED"}

        name = prefs.new_profile_name.strip() or f"Profile {len(prefs.profiles) + 1}"
        snapshot = json.dumps(_serialize_prefs_rules(prefs))

        existing_idx = next(
            (i for i, p in enumerate(prefs.profiles) if p.name.lower() == name.lower()),
            None,
        )
        if existing_idx is not None:
            existing = prefs.profiles[existing_idx]
            existing.name = name
            existing.rules_json = snapshot
            prefs.active_profile_index = existing_idx
            self.report({"INFO"}, f"Updated profile '{name}'")
        else:
            profile = prefs.profiles.add()
            profile.name = name
            profile.rules_json = snapshot
            prefs.active_profile_index = len(prefs.profiles) - 1
            self.report({"INFO"}, f"Saved profile '{name}'")

        prefs.new_profile_name = ""
        return {"FINISHED"}


def load_profile_by_index(prefs, idx: int, force: bool = False) -> str | None:
    """Load and apply a Workflow Profile by index. Returns profile name on success, or None."""
    if prefs is None or not (0 <= idx < len(prefs.profiles)):
        return None
    profile = prefs.profiles[idx]
    try:
        data = json.loads(profile.rules_json)
    except Exception:
        return None

    _apply_serialized_rules(prefs, data, replace_order=True)
    core.sync_rules_with_discovered_tabs(prefs)
    core.apply_rules(prefs, force=force)
    prefs.active_profile_index = idx
    return profile.name


class NPANEL_OT_profile_load(bpy.types.Operator):
    bl_idname = "npanel_org.profile_load"
    bl_label = "Apply Workflow Profile"
    bl_description = "Load and apply this Workflow Profile to the 3D Viewport N-Panel"
    bl_options = {"REGISTER"}

    profile_index: IntProperty(default=-1)

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None or len(prefs.profiles) == 0:
            return {"CANCELLED"}

        idx = self.profile_index if self.profile_index >= 0 else prefs.active_profile_index
        name = load_profile_by_index(prefs, idx)
        if name is None:
            self.report({"ERROR"}, "Failed to load Workflow Profile")
            return {"CANCELLED"}

        self.report({"INFO"}, f"Applied profile '{name}'")
        return {"FINISHED"}


class NPANEL_OT_profile_bind_workspace(bpy.types.Operator):
    bl_idname = "npanel_org.profile_bind_workspace"
    bl_label = "Link Profile to Workspace"
    bl_description = "Link or unlink the active Workflow Profile to the current Blender Workspace for automatic switching"
    bl_options = {"REGISTER"}

    def execute(self, context):
        prefs = core.get_prefs(context)
        ws = getattr(context, "workspace", None)
        if prefs is None or ws is None or not (0 <= prefs.active_profile_index < len(prefs.profiles)):
            return {"CANCELLED"}

        profile = prefs.profiles[prefs.active_profile_index]
        if profile.workspace_name.strip().lower() == ws.name.lower():
            profile.workspace_name = ""
            self.report({"INFO"}, f"Unlinked '{profile.name}' from workspace '{ws.name}'")
        else:
            # Ensure no other profile is bound to the same workspace
            for other in prefs.profiles:
                if other != profile and other.workspace_name.strip().lower() == ws.name.lower():
                    other.workspace_name = ""
            profile.workspace_name = ws.name
            self.report({"INFO"}, f"Linked '{profile.name}' to workspace '{ws.name}'")
        return {"FINISHED"}


class NPANEL_OT_profile_delete(bpy.types.Operator):
    bl_idname = "npanel_org.profile_delete"
    bl_label = "Delete Workflow Profile"
    bl_description = "Delete the selected Workflow Profile"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None or len(prefs.profiles) == 0:
            return {"CANCELLED"}

        idx = prefs.active_profile_index
        if 0 <= idx < len(prefs.profiles):
            name = prefs.profiles[idx].name
            prefs.profiles.remove(idx)
            prefs.active_profile_index = min(idx, max(0, len(prefs.profiles) - 1))
            self.report({"INFO"}, f"Deleted profile '{name}'")
            return {"FINISHED"}
        return {"CANCELLED"}


_PENDING_LAUNCHER_REOPEN = None


def _reopen_quick_launcher(context=None):
    if bpy.app.background:
        return
    global _PENDING_LAUNCHER_REOPEN
    # The popup's area/region (and even the window reference) can be invalid once the popup
    # has closed, so everything is resolved fresh inside the timer callback.
    def _timer_cb():
        wm = getattr(bpy.context, "window_manager", None)
        target_win = None
        target_area = None
        target_region = None
        if wm is not None:
            windows = list(wm.windows)
            for w in windows:
                screen = w.screen
                if screen is None:
                    continue
                if any(a.type == "VIEW_3D" for a in screen.areas):
                    target_win = w
                    break
            if target_win is None and windows:
                target_win = windows[0]
        if target_win is not None and target_win.screen is not None:
            areas = target_win.screen.areas
            for a in areas:
                if a.type == "VIEW_3D":
                    target_area = a
                    break
            if target_area is None and len(areas) > 0:
                target_area = areas[0]
            if target_area is not None:
                target_region = next(
                    (r for r in target_area.regions if r.type == "WINDOW"), None
                )
        override = {}
        if target_win is not None:
            override["window"] = target_win
        if target_area is not None:
            override["area"] = target_area
        if target_region is not None:
            override["region"] = target_region
        try:
            if override:
                with bpy.context.temp_override(**override):
                    bpy.ops.npanel_org.quick_launcher("INVOKE_DEFAULT")
            else:
                bpy.ops.npanel_org.quick_launcher("INVOKE_DEFAULT")
        except Exception:
            pass
        return None

    if (
        _PENDING_LAUNCHER_REOPEN is not None
        and bpy.app.timers.is_registered(_PENDING_LAUNCHER_REOPEN)
    ):
        bpy.app.timers.unregister(_PENDING_LAUNCHER_REOPEN)
    _PENDING_LAUNCHER_REOPEN = _timer_cb
    bpy.app.timers.register(_timer_cb, first_interval=0.01)


class NPANEL_OT_clear_search(bpy.types.Operator):
    bl_idname = "npanel_org.clear_search"
    bl_label = "Clear Search"
    bl_description = "Clear the Quick Launcher search filter"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        context.window_manager.npanel_org_search = ""
        context.window_manager.npanel_org_selected_tab = ""
        _reopen_quick_launcher(context)
        return {"FINISHED"}


class NPANEL_OT_clear_sidebar_search(bpy.types.Operator):
    bl_idname = "npanel_org.clear_sidebar_search"
    bl_label = "Clear Tab Search"
    bl_description = "Clear the N-Panel Organizer tab search box"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        context.window_manager.npanel_org_sidebar_search = ""
        return {"FINISHED"}


class NPANEL_OT_clear_tab_search(bpy.types.Operator):
    bl_idname = "npanel_org.clear_tab_search"
    bl_label = "Clear Tab Search"
    bl_description = "Clear the preferences tab search box"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is not None:
            prefs.tab_search = ""
        return {"FINISHED"}


class NPANEL_OT_select_launcher_tab(bpy.types.Operator):
    bl_idname = "npanel_org.select_launcher_tab"
    bl_label = "Select Tab"
    bl_description = "Expand this tab's panels in the Quick Launcher"
    bl_options = {"INTERNAL"}

    tab_name: StringProperty(default="")

    def execute(self, context):
        context.window_manager.npanel_org_selected_tab = self.tab_name
        _reopen_quick_launcher(context)
        return {"FINISHED"}


class NPANEL_OT_quick_toggle_rule(bpy.types.Operator):
    bl_idname = "npanel_org.quick_toggle_rule"
    bl_label = "Toggle Tab Pin/Hide"
    bl_description = "Pin or hide this tab directly from the Quick Launcher and apply immediately"
    bl_options = {"INTERNAL"}

    source_tab: StringProperty(default="")
    action: EnumProperty(
        items=[("PIN", "Pin", ""), ("HIDE", "Hide", "")],
        default="PIN",
    )

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None or not self.source_tab:
            return {"CANCELLED"}

        core.sync_rules_with_discovered_tabs(prefs)
        rule = next((r for r in prefs.tab_rules if r.source_tab == self.source_tab), None)
        if rule is None:
            return {"CANCELLED"}

        with core.suppress_auto_apply():
            if self.action == "PIN":
                rule.pinned = not rule.pinned
            elif self.action == "HIDE":
                rule.hidden = not rule.hidden

        core.apply_rules(prefs)
        _reopen_quick_launcher(context)
        return {"FINISHED"}


class NPANEL_OT_open_prefs(bpy.types.Operator):
    bl_idname = "npanel_org.open_prefs"
    bl_label = "Organizer Settings"
    bl_description = "Open N-Panel Organizer preferences to group, rename, or hide tabs"
    bl_options = {"REGISTER"}

    def execute(self, context):
        bpy.ops.screen.userpref_show("INVOKE_DEFAULT")
        context.preferences.active_section = "ADDONS"
        bpy.ops.preferences.addon_show(module=__package__)
        return {"FINISHED"}


class NPANEL_OT_export_config(bpy.types.Operator, ExportHelper):
    bl_idname = "npanel_org.export_config"
    bl_label = "Export Rules (JSON)"
    bl_description = "Save your N-Panel tab rules to a JSON file"

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None:
            return {"CANCELLED"}

        data = _serialize_prefs_rules(prefs, include_profiles=True)
        try:
            Path(self.filepath).write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception as exc:
            self.report({"ERROR"}, f"Failed to export rules: {exc}")
            return {"CANCELLED"}
        p_count = len(data.get("profiles", []))
        self.report({"INFO"}, f"Exported {len(data['rules'])} rule(s) & {p_count} profile(s) to {Path(self.filepath).name}")
        return {"FINISHED"}


class NPANEL_OT_import_config(bpy.types.Operator, ImportHelper):
    bl_idname = "npanel_org.import_config"
    bl_label = "Import Rules (JSON)"
    bl_description = "Load N-Panel tab rules from a JSON file"

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        prefs = core.get_prefs(context)
        if prefs is None:
            return {"CANCELLED"}

        try:
            data = json.loads(Path(self.filepath).read_text(encoding="utf-8"))
        except Exception as exc:
            self.report({"ERROR"}, f"Failed to read JSON: {exc}")
            return {"CANCELLED"}

        if not isinstance(data, dict):
            self.report({"ERROR"}, "Invalid config file: expected a JSON object")
            return {"CANCELLED"}

        imported = _apply_serialized_rules(prefs, data, replace_order=True)
        core.sync_rules_with_discovered_tabs(prefs)
        core.apply_rules(prefs)
        self.report({"INFO"}, f"Imported and applied {imported} rule(s)")
        return {"FINISHED"}


def _format_disambiguated_label(tab_name: str, panel_label: str) -> str:
    if not panel_label or panel_label.lower() == tab_name.lower():
        return tab_name
    return f"{tab_name}: {panel_label}"


class NPANEL_OT_quick_launcher(bpy.types.Operator):
    bl_idname = "npanel_org.quick_launcher"
    bl_label = "N-Panel Quick Launcher"
    bl_description = "Search and open any 3D Viewport N-Panel right under your cursor (Alt+Shift+N)"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self, width=380)

    def execute(self, context):
        return {"FINISHED"}

    def draw(self, context):
        layout = self.layout
        wm = context.window_manager
        prefs = core.get_prefs(context)

        # Header
        header = layout.row(align=True)
        header.label(text="N-Panel Quick Launcher", icon="VIEWZOOM")
        header.prop(wm, "npanel_org_launcher_edit", text="", icon="MODIFIER", toggle=True)
        header.prop(wm, "npanel_org_show_builtin", text="", icon="BLENDER", toggle=True)
        header.operator("npanel_org.open_prefs", text="", icon="PREFERENCES")

        # 1-Click Workflow Profiles bar (if any profiles exist)
        if prefs is not None and len(prefs.profiles) > 0:
            max_profiles = 9
            p_box = layout.box()
            p_grid = p_box.grid_flow(row_major=True, columns=3, even_columns=True, align=True)
            for idx, profile in enumerate(prefs.profiles[:max_profiles]):
                op = p_grid.operator(
                    "npanel_org.profile_load",
                    text=profile.name,
                    icon="PRESET",
                    depress=(idx == prefs.active_profile_index),
                )
                op.profile_index = idx
            if len(prefs.profiles) > max_profiles:
                p_box.label(
                    text=f"...+{len(prefs.profiles) - max_profiles} more in Organizer tab",
                    icon="INFO",
                )

        # Search bar
        search_row = layout.row(align=True)
        search_row.prop(wm, "npanel_org_search", text="", icon="VIEWZOOM", placeholder="Filter tabs or panels...")
        if wm.npanel_org_search or wm.npanel_org_selected_tab:
            search_row.operator("npanel_org.clear_search", text="", icon="X")

        needle = wm.npanel_org_search.strip().lower()
        include_builtin = bool(wm.npanel_org_show_builtin)
        edit_mode = bool(wm.npanel_org_launcher_edit)
        active_tabs = core.get_active_tabs_and_panels(include_builtin=include_builtin)

        # Quick Pin/Hide curation mode inside the launcher
        if edit_mode and prefs is not None:
            ebox = layout.box()
            ebox.label(text="Quick Curate (Pin / Hide)", icon="MODIFIER")
            shown = 0
            for rule in prefs.tab_rules:
                if not rule.is_present:
                    continue
                if needle and needle not in rule.source_tab.lower() and needle not in rule.target_tab.lower():
                    continue
                if shown >= 16:
                    ebox.label(text="...type in search to filter more tabs", icon="INFO")
                    break
                rrow = ebox.row(align=True)
                p_op = rrow.operator(
                    "npanel_org.quick_toggle_rule",
                    text="",
                    icon="PINNED" if rule.pinned else "UNPINNED",
                    depress=rule.pinned,
                )
                p_op.source_tab = rule.source_tab
                p_op.action = "PIN"

                h_op = rrow.operator(
                    "npanel_org.quick_toggle_rule",
                    text="",
                    icon="HIDE_ON" if rule.hidden else "HIDE_OFF",
                    depress=rule.hidden,
                )
                h_op.source_tab = rule.source_tab
                h_op.action = "HIDE"

                label = rule.target_tab.strip() or rule.source_tab
                rrow.label(text=label)
                shown += 1
            return

        # Identify pinned original tab names
        pinned_originals: set[str] = set()
        if prefs is not None:
            pinned_originals = {r.source_tab for r in prefs.tab_rules if r.pinned and not r.hidden}

        pinned_panels: list[tuple[str, type]] = []
        non_pinned_tabs: dict[str, list[type]] = {}

        for tab_name, panels in active_tabs.items():
            matched_non_pinned: list[type] = []
            for cls in panels:
                if not core.panel_poll_ok(cls, context):
                    continue
                label = core.get_panel_label(cls)
                orig_cat = core.record_original_category(cls)
                if needle:
                    haystack = (tab_name.lower(), label.lower(), orig_cat.lower())
                    if not any(needle in text for text in haystack):
                        continue
                if orig_cat in pinned_originals:
                    pinned_panels.append((tab_name, cls))
                else:
                    matched_non_pinned.append(cls)

            if matched_non_pinned:
                non_pinned_tabs[tab_name] = matched_non_pinned

        # Pinned section (never duplicated below, disambiguated labels, capped to prevent overflow)
        if pinned_panels:
            max_pinned = 16
            pbox = layout.box()
            pbox.label(text="Pinned", icon="PINNED")
            grid = pbox.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            for tab_name, cls in pinned_panels[:max_pinned]:
                pid = core.get_panel_id(cls)
                btn_text = _format_disambiguated_label(tab_name, core.get_panel_label(cls))
                grid.popover(panel=pid, text=btn_text)
            if len(pinned_panels) > max_pinned:
                pbox.label(
                    text=f"...+{len(pinned_panels) - max_pinned} more pinned (type to filter)",
                    icon="INFO",
                )

        # Search mode: show matching non-pinned panels directly (capped to prevent overflow)
        if needle:
            if not non_pinned_tabs and not pinned_panels:
                empty = layout.box()
                empty.label(text=f"No active panels match '{wm.npanel_org_search}'", icon="INFO")
            elif non_pinned_tabs:
                sbox = layout.box()
                sbox.label(text="Matches", icon="VIEWZOOM")
                col = sbox.column(align=True)
                shown = 0
                total_matches = sum(len(v) for v in non_pinned_tabs.values())
                for tab_name, panels in non_pinned_tabs.items():
                    for cls in panels:
                        if shown >= 16:
                            break
                        pid = core.get_panel_id(cls)
                        btn_text = _format_disambiguated_label(tab_name, core.get_panel_label(cls))
                        col.popover(panel=pid, text=btn_text)
                        shown += 1
                    if shown >= 16:
                        break
                if total_matches > shown:
                    sbox.label(text=f"...+{total_matches - shown} more (type more to narrow)", icon="INFO")
        else:
            # Compact browse mode: 2-column tab grid (or expanded selected tab) so popup never overflows
            selected_tab = wm.npanel_org_selected_tab
            if selected_tab and selected_tab in non_pinned_tabs:
                tbox = layout.box()
                trow = tbox.row(align=True)
                back = trow.operator("npanel_org.select_launcher_tab", text="", icon="BACK")
                back.tab_name = ""
                trow.label(text=selected_tab)
                col = tbox.column(align=True)
                for cls in non_pinned_tabs[selected_tab]:
                    pid = core.get_panel_id(cls)
                    col.popover(panel=pid, text=core.get_panel_label(cls))
            elif non_pinned_tabs:
                tbox = layout.box()
                tbox.label(text="Tabs (click to expand)", icon="OUTLINER")
                grid = tbox.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
                for tab_name, panels in non_pinned_tabs.items():
                    if len(panels) == 1:
                        # Single-panel tab: open popover directly in 1 click!
                        pid = core.get_panel_id(panels[0])
                        grid.popover(panel=pid, text=tab_name)
                    else:
                        op = grid.operator(
                            "npanel_org.select_launcher_tab",
                            text=f"{tab_name} ({len(panels)})",
                        )
                        op.tab_name = tab_name
            elif not pinned_panels:
                empty = layout.box()
                empty.label(text="No addon N-Panels active in this mode", icon="INFO")
                empty.label(text="Click the Blender icon above to include built-in tabs")

        # Footer quick actions
        layout.separator()
        foot = layout.row(align=True)
        foot.operator("npanel_org.scan_tabs", text="Scan", icon="FILE_REFRESH")
        foot.operator("npanel_org.apply_rules", text="Apply", icon="CHECKMARK")
        foot.operator("npanel_org.reset_all", text="Restore", icon="LOOP_BACK")


CLASSES = (
    NPANEL_OT_scan_tabs,
    NPANEL_OT_apply_rules,
    NPANEL_OT_reset_all,
    NPANEL_OT_clear_rules,
    NPANEL_OT_move_rule,
    NPANEL_OT_batch_visibility,
    NPANEL_OT_sort_rules,
    NPANEL_OT_clear_unloaded,
    NPANEL_OT_profile_save,
    NPANEL_OT_profile_load,
    NPANEL_OT_profile_bind_workspace,
    NPANEL_OT_profile_delete,
    NPANEL_OT_clear_search,
    NPANEL_OT_clear_sidebar_search,
    NPANEL_OT_clear_tab_search,
    NPANEL_OT_select_launcher_tab,
    NPANEL_OT_quick_toggle_rule,
    NPANEL_OT_open_prefs,
    NPANEL_OT_export_config,
    NPANEL_OT_import_config,
    NPANEL_OT_quick_launcher,
)
