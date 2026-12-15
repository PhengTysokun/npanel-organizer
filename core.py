from __future__ import annotations

import logging
from collections import defaultdict
from contextlib import contextmanager
from typing import Any, Iterable

import bpy

log = logging.getLogger(__name__)

BUILTIN_TABS = frozenset({"Item", "Tool", "View"})

# Non-destructive runtime tracking (maps Panel class -> original bl_category)
_ORIGINAL_CATEGORIES: dict[type, str] = {}

# Original bl_order tracking (maps Panel class -> (had_own_bl_order, original_value))
_ORIGINAL_ORDERS: dict[type, tuple[bool, Any]] = {}

# Panels currently hidden via poll() override:
# maps Panel class -> (had_own_poll_in_dict, original_descriptor_or_None)
_HIDDEN_POLLS: dict[type, tuple[bool, Any]] = {}

# Guard to suppress debounced auto-apply during bulk programmatic updates
_SUPPRESS_DEPTH = 0

# Cached discovered panels per original tab name (refreshed on scan/apply/reset)
_DISCOVERED_CACHE: dict[str, list[type]] | None = None

# Which `protect_builtin` flag the discovered cache was built with
_DISCOVERED_CACHE_PROTECT: bool | None = None

# Cached names of Blender's built-in N-Panel tabs (detected from `bl_ui` panels)
_BUILTIN_TAB_NAMES_CACHE: frozenset[str] | None = None

# Last panel order + target categories applied to the N-panel (avoids redundant re-registration)
_LAST_APPLIED_ORDER: list[tuple[type, str]] | None = None


def invalidate_panel_cache() -> None:
    global _DISCOVERED_CACHE, _DISCOVERED_CACHE_PROTECT, _BUILTIN_TAB_NAMES_CACHE
    _DISCOVERED_CACHE = None
    _DISCOVERED_CACHE_PROTECT = None
    _BUILTIN_TAB_NAMES_CACHE = None


def panel_poll_ok(cls: type, context) -> bool:
    poll = getattr(cls, "poll", None)
    if poll is None:
        return True
    try:
        return bool(poll(context))
    except Exception:
        return False


def get_cached_panels_for_tab(source_tab: str, protect_builtin: bool = True) -> list[type]:
    global _DISCOVERED_CACHE, _DISCOVERED_CACHE_PROTECT
    protect_builtin = bool(protect_builtin)
    if _DISCOVERED_CACHE is None or _DISCOVERED_CACHE_PROTECT != protect_builtin:
        _DISCOVERED_CACHE = discover_tabs(protect_builtin=protect_builtin)
        _DISCOVERED_CACHE_PROTECT = protect_builtin
    return _DISCOVERED_CACHE.get(source_tab, [])


@contextmanager
def suppress_auto_apply():
    global _SUPPRESS_DEPTH
    _SUPPRESS_DEPTH += 1
    try:
        yield
    finally:
        _SUPPRESS_DEPTH = max(0, _SUPPRESS_DEPTH - 1)


def _debounced_apply_timer():
    prefs = get_prefs()
    if prefs is not None:
        apply_rules(prefs)
    return None


def schedule_auto_apply(delay: float = 0.2) -> None:
    """Safely schedule apply_rules() after rapid UI edits settle."""
    if _SUPPRESS_DEPTH > 0:
        return
    if bpy.app.timers.is_registered(_debounced_apply_timer):
        bpy.app.timers.unregister(_debounced_apply_timer)
    bpy.app.timers.register(_debounced_apply_timer, first_interval=delay)


def cancel_auto_apply() -> None:
    if bpy.app.timers.is_registered(_debounced_apply_timer):
        bpy.app.timers.unregister(_debounced_apply_timer)


@classmethod
def _hidden_poll(cls, context) -> bool:
    return False


def get_prefs(context=None):
    ctx = context or bpy.context
    if ctx is None or not hasattr(ctx, "preferences"):
        return None
    addon = ctx.preferences.addons.get(__package__)
    return addon.preferences if addon else None


def get_panel_id(cls: type) -> str:
    return getattr(cls, "bl_idname", "") or cls.__name__


def get_panel_label(cls: type) -> str:
    return getattr(cls, "bl_label", "") or get_panel_id(cls)


def is_panel_hidden(cls: type) -> bool:
    return cls in _HIDDEN_POLLS


def _iter_panel_subclasses(base: type = bpy.types.Panel) -> Iterable[type]:
    seen: set[type] = set()
    stack = list(base.__subclasses__())
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        yield cls
        stack.extend(cls.__subclasses__())


def _is_own_panel(cls: type) -> bool:
    mod = getattr(cls, "__module__", "") or ""
    return bool(__package__) and (mod == __package__ or mod.startswith(f"{__package__}."))


def _is_builtin_draw_module(cls: type) -> bool:
    """Return True for Blender's own panel classes (shipped inside the `bl_ui` package)."""
    mod = getattr(cls, "__module__", "") or ""
    return mod == "bl_ui" or mod.startswith("bl_ui.")


def get_builtin_tab_names() -> frozenset[str]:
    """Return the names of Blender's built-in N-Panel tabs (Item, Tool, View, Animation, ...).

    Detection is based on the categories used by Blender's own ``bl_ui`` panels so that new
    built-in tabs (such as the ``Animation`` tab added in Blender 5.x) are picked up too.
    """
    global _BUILTIN_TAB_NAMES_CACHE
    if _BUILTIN_TAB_NAMES_CACHE is not None:
        return _BUILTIN_TAB_NAMES_CACHE
    names = set(BUILTIN_TABS)
    for cls in _iter_panel_subclasses():
        if not _is_builtin_draw_module(cls):
            continue
        if getattr(cls, "bl_space_type", None) != "VIEW_3D":
            continue
        if getattr(cls, "bl_region_type", None) != "UI":
            continue
        cat = getattr(cls, "bl_category", "") or ""
        if cat:
            names.add(cat)
    _BUILTIN_TAB_NAMES_CACHE = frozenset(names)
    return _BUILTIN_TAB_NAMES_CACHE


def _is_view3d_npanel(cls: type) -> bool:
    if _is_own_panel(cls):
        return False
    if getattr(cls, "__module__", "") == "bpy_types":
        return False
    return (
        getattr(cls, "bl_space_type", None) == "VIEW_3D"
        and getattr(cls, "bl_region_type", None) == "UI"
    )


def _is_registered(cls: type) -> bool:
    return bool(getattr(cls, "is_registered", False))


def is_panel_registered(cls: type) -> bool:
    return _is_registered(cls)


def _all_known_view3d_panels() -> list[type]:
    """Return all currently registered VIEW_3D UI panels."""
    found: dict[str, type] = {}
    for cls in _iter_panel_subclasses():
        if not _is_view3d_npanel(cls):
            continue
        if _is_registered(cls):
            found[get_panel_id(cls)] = cls
    return list(found.values())


def _build_children_map(panels: list[type]) -> dict[str, list[type]]:
    children: dict[str, list[type]] = defaultdict(list)
    for cls in panels:
        parent_id = getattr(cls, "bl_parent_id", "") or ""
        if parent_id:
            children[parent_id].append(cls)
    return children


def _collect_descendants_top_down(root_id: str, children_map: dict[str, list[type]]) -> list[type]:
    ordered: list[type] = []
    queue = list(children_map.get(root_id, ()))
    visited: set[str] = {root_id}
    while queue:
        cls = queue.pop(0)
        pid = get_panel_id(cls)
        if pid in visited:
            continue
        visited.add(pid)
        ordered.append(cls)
        queue.extend(children_map.get(pid, ()))
    return ordered


def record_original_category(cls: type) -> str:
    if cls not in _ORIGINAL_CATEGORIES:
        _ORIGINAL_CATEGORIES[cls] = getattr(cls, "bl_category", "") or "Misc"
    return _ORIGINAL_CATEGORIES[cls]


def _get_original_order(cls: type) -> int:
    if cls in _ORIGINAL_ORDERS:
        had_own, orig = _ORIGINAL_ORDERS[cls]
        return int(orig) if had_own and isinstance(orig, int) else 0
    val = getattr(cls, "bl_order", 0)
    return int(val) if isinstance(val, int) else 0


def _apply_panel_order(cls: type, order: int) -> None:
    if cls not in _ORIGINAL_ORDERS:
        had_own = "bl_order" in cls.__dict__
        orig = cls.__dict__.get("bl_order") if had_own else None
        _ORIGINAL_ORDERS[cls] = (had_own, orig)
    cls.bl_order = order


def _restore_panel_order(cls: type) -> None:
    if cls not in _ORIGINAL_ORDERS:
        return
    had_own, orig = _ORIGINAL_ORDERS.pop(cls)
    if had_own:
        cls.bl_order = orig
    elif "bl_order" in cls.__dict__:
        delattr(cls, "bl_order")


def discover_tabs(protect_builtin: bool = True) -> dict[str, list[type]]:
    """Return mapping of original_tab_name -> list of top-level Panel classes."""
    tabs: dict[str, list[type]] = defaultdict(list)
    builtin_names = get_builtin_tab_names()
    for cls in _all_known_view3d_panels():
        if getattr(cls, "bl_parent_id", ""):
            continue
        orig_cat = record_original_category(cls)
        if protect_builtin and orig_cat in builtin_names:
            continue
        tabs[orig_cat].append(cls)

    for cat in tabs:
        tabs[cat].sort(key=lambda c: (_get_original_order(c), get_panel_label(c).lower(), get_panel_id(c)))
    return dict(sorted(tabs.items(), key=lambda kv: kv[0].lower()))


def is_tab_loaded(tab_name: str) -> bool:
    """Return True if any registered 3D Viewport N-Panel currently belongs to `tab_name`."""
    target = (tab_name or "").strip().lower()
    if not target:
        return False
    for cls in _all_known_view3d_panels():
        if getattr(cls, "bl_parent_id", ""):
            continue
        if record_original_category(cls).lower() == target:
            return True
    return False


def get_active_tabs_and_panels(include_builtin: bool = False) -> dict[str, list[type]]:
    """Return currently visible (non-hidden) top-level panels grouped by their current bl_category."""
    tabs: dict[str, list[type]] = defaultdict(list)
    builtin_names = get_builtin_tab_names()
    for cls in _iter_panel_subclasses():
        if not _is_view3d_npanel(cls) or not _is_registered(cls):
            continue
        if is_panel_hidden(cls):
            continue
        if getattr(cls, "bl_parent_id", ""):
            continue
        orig_cat = record_original_category(cls)
        if not include_builtin and orig_cat in builtin_names:
            continue
        cur_cat = getattr(cls, "bl_category", "") or "Misc"
        tabs[cur_cat].append(cls)

    for cat in tabs:
        tabs[cat].sort(key=lambda c: (get_panel_label(c).lower(), get_panel_id(c)))
    return dict(sorted(tabs.items(), key=lambda kv: kv[0].lower()))


def sync_rules_with_discovered_tabs(prefs) -> tuple[int, int]:
    """Ensure prefs.tab_rules has an entry for every discovered N-panel tab.

    Returns (added_count, total_tabs).
    """
    discovered = discover_tabs(protect_builtin=prefs.protect_builtin_tabs)
    global _DISCOVERED_CACHE, _DISCOVERED_CACHE_PROTECT
    _DISCOVERED_CACHE = discovered
    _DISCOVERED_CACHE_PROTECT = bool(prefs.protect_builtin_tabs)
    existing = {rule.source_tab: rule for rule in prefs.tab_rules}
    added = 0

    with suppress_auto_apply():
        for tab_name, panels in discovered.items():
            if tab_name in existing:
                existing[tab_name].panel_count = len(panels)
                existing[tab_name].is_present = True
            else:
                rule = prefs.tab_rules.add()
                rule.source_tab = tab_name
                rule.target_tab = ""
                rule.hidden = False
                rule.pinned = False
                rule.panel_count = len(panels)
                rule.is_present = True
                added += 1

        for tab_name, rule in existing.items():
            if tab_name not in discovered:
                rule.panel_count = 0
                rule.is_present = False

    return added, len(discovered)


def _safe_unregister(cls: type) -> bool:
    if not _is_registered(cls):
        return True
    try:
        bpy.utils.unregister_class(cls)
        return True
    except Exception as exc:
        log.warning("N-Panel Organizer: failed to unregister %s: %s", get_panel_id(cls), exc)
        return False


def _safe_register(cls: type) -> bool:
    if _is_registered(cls):
        return True
    try:
        bpy.utils.register_class(cls)
        return True
    except Exception as exc:
        log.warning("N-Panel Organizer: failed to register %s: %s", get_panel_id(cls), exc)
        return False


def _apply_poll_hidden(cls: type) -> None:
    """Record original poll descriptor and override poll to always return False."""
    if cls not in _HIDDEN_POLLS:
        had_own = "poll" in cls.__dict__
        orig = cls.__dict__.get("poll") if had_own else None
        _HIDDEN_POLLS[cls] = (had_own, orig)
    cls.poll = _hidden_poll


def _restore_poll(cls: type) -> None:
    """Restore original poll descriptor if previously hidden."""
    if cls not in _HIDDEN_POLLS:
        return
    had_own, orig = _HIDDEN_POLLS.pop(cls)
    if had_own:
        cls.poll = orig
    else:
        if "poll" in cls.__dict__:
            delattr(cls, "poll")


def _reregister_with_rollback(
    cls: type,
    children_map: dict[str, list[type]],
    new_category: str | None = None,
    hide: bool | None = None,
) -> bool:
    """Safely re-register a root panel (and its descendants) with optional category/poll changes.

    If re-registration fails, rolls back category & poll changes and restores the panel.
    """
    pid = get_panel_id(cls)
    old_cat = getattr(cls, "bl_category", "") or "Misc"
    was_hidden = is_panel_hidden(cls)
    descendants = [
        c for c in _collect_descendants_top_down(pid, children_map) if _is_registered(c)
    ]

    for child in reversed(descendants):
        _safe_unregister(child)
    if not _safe_unregister(cls):
        for child in descendants:
            _safe_register(child)
        return False

    if new_category is not None:
        cls.bl_category = new_category
    if hide is True:
        _apply_poll_hidden(cls)
    elif hide is False:
        _restore_poll(cls)

    if _safe_register(cls):
        for child in descendants:
            _safe_register(child)
        return True

    # Rollback so the panel never vanishes from Blender
    cls.bl_category = old_cat
    if hide is True and not was_hidden:
        _restore_poll(cls)
    elif hide is False and was_hidden:
        _apply_poll_hidden(cls)

    _safe_register(cls)
    for child in descendants:
        _safe_register(child)
    return False


def _hide_root_panel(cls: type, children_map: dict[str, list[type]]) -> bool:
    if is_panel_hidden(cls) and _is_registered(cls):
        return True
    return _reregister_with_rollback(cls, children_map, hide=True)


def _unhide_root_panel(cls: type, children_map: dict[str, list[type]]) -> bool:
    if not is_panel_hidden(cls):
        return True
    return _reregister_with_rollback(cls, children_map, hide=False)


def _set_panel_category(cls: type, target_category: str, children_map: dict[str, list[type]]) -> bool:
    current = getattr(cls, "bl_category", "") or "Misc"
    if current == target_category and _is_registered(cls) and not is_panel_hidden(cls):
        return True
    return _reregister_with_rollback(
        cls,
        children_map,
        new_category=target_category,
        hide=False if is_panel_hidden(cls) else None,
    )


def _reorder_visible_panels(
    ordered_panels: list[tuple[type, str]],
    children_map: dict[str, list[type]],
) -> tuple[int, int]:
    """Unregister and re-register visible root panels in exact order so Blender
    places earlier tabs at the top of the N-panel, with rollback on failure.
    """
    staged: list[tuple[type, str, str, bool, list[type]]] = []
    errors = 0

    # Phase 1: Unregister all target panels (and their descendants bottom-up)
    for cls, target_cat in ordered_panels:
        pid = get_panel_id(cls)
        old_cat = getattr(cls, "bl_category", "") or "Misc"
        was_hidden = is_panel_hidden(cls)
        descendants = [
            c for c in _collect_descendants_top_down(pid, children_map) if _is_registered(c)
        ]

        if _is_registered(cls):
            for child in reversed(descendants):
                _safe_unregister(child)
            if not _safe_unregister(cls):
                for child in descendants:
                    _safe_register(child)
                errors += 1
                continue

        staged.append((cls, target_cat, old_cat, was_hidden, descendants))

    # Phase 2: Re-register in exact desired order (parents before descendants)
    # Assign strictly increasing bl_order (1000+) so Blender's C++ panel sort
    # respects our exact tab order even when third-party addons define custom bl_order.
    reordered = 0
    for idx, (cls, target_cat, old_cat, was_hidden, descendants) in enumerate(staged):
        had_saved_order = cls in _ORIGINAL_ORDERS
        prev_order = getattr(cls, "bl_order", None)
        cls.bl_category = target_cat
        _apply_panel_order(cls, 1000 + idx)
        if was_hidden:
            _restore_poll(cls)

        if _safe_register(cls):
            reordered += 1
            for child in descendants:
                _safe_register(child)
        else:
            # Rollback this panel so it never disappears
            cls.bl_category = old_cat
            if not had_saved_order:
                _restore_panel_order(cls)
            elif prev_order is not None:
                cls.bl_order = prev_order
            if was_hidden:
                _apply_poll_hidden(cls)
            _safe_register(cls)
            for child in descendants:
                _safe_register(child)
            errors += 1

    return reordered, errors


def _restore_protected_builtin_panels(children_map: dict[str, list[type]]) -> int:
    """Restore any built-in panels (Item/Tool/View/...) modified before protection was re-enabled."""
    restored = 0
    builtin_names = get_builtin_tab_names()
    for cls, orig_cat in list(_ORIGINAL_CATEGORIES.items()):
        if orig_cat not in builtin_names or not _is_registered(cls):
            continue
        cur_cat = getattr(cls, "bl_category", "") or "Misc"
        if is_panel_hidden(cls) or cur_cat != orig_cat:
            if _reregister_with_rollback(cls, children_map, new_category=orig_cat, hide=False):
                restored += 1
    return restored


def _has_npanel_customizations(prefs, discovered: dict[str, list[type]], ordered_sources: list[str]) -> bool:
    """Return True if any rule or ordering actually changes the 3D Viewport N-Panel."""
    float_pinned = prefs.pin_mode in {"PIN_TO_TOP", "PINNED_TAB"}
    for rule in prefs.tab_rules:
        if rule.source_tab not in discovered:
            continue
        if rule.hidden:
            return True
        if rule.target_tab.strip() and rule.target_tab.strip() != rule.source_tab:
            return True
        if float_pinned and rule.pinned:
            return True
    default_order = list(discovered.keys())
    return ordered_sources != default_order


def apply_rules(prefs, force: bool = False) -> dict[str, int]:
    """Apply all TabRule settings non-destructively, respecting user rule order & Pin-to-Top."""
    global _LAST_APPLIED_ORDER, _DISCOVERED_CACHE, _DISCOVERED_CACHE_PROTECT
    all_panels = _all_known_view3d_panels()
    children_map = _build_children_map(all_panels)
    stats = {"moved": 0, "hidden": 0, "restored": 0, "errors": 0}

    if prefs.protect_builtin_tabs:
        stats["restored"] += _restore_protected_builtin_panels(children_map)

    discovered = discover_tabs(protect_builtin=prefs.protect_builtin_tabs)
    _DISCOVERED_CACHE = discovered
    _DISCOVERED_CACHE_PROTECT = bool(prefs.protect_builtin_tabs)
    rules_by_source = {rule.source_tab: rule for rule in prefs.tab_rules}

    # Preserve exact user rule order from prefs.tab_rules, followed by any new/unlisted tabs
    ordered_sources: list[str] = []
    seen_sources: set[str] = set()
    for rule in prefs.tab_rules:
        if rule.source_tab in discovered and rule.source_tab not in seen_sources:
            ordered_sources.append(rule.source_tab)
            seen_sources.add(rule.source_tab)
    for src in discovered:
        if src not in seen_sources:
            ordered_sources.append(src)
            seen_sources.add(src)

    pinned_tab_name = (prefs.pinned_tab_name or "Pinned").strip() or "Pinned"
    float_pinned = prefs.pin_mode in {"PIN_TO_TOP", "PINNED_TAB"}

    pinned_visible: list[tuple[type, str]] = []
    regular_visible: list[tuple[type, str]] = []

    for source_tab in ordered_sources:
        panels = discovered[source_tab]
        rule = rules_by_source.get(source_tab)

        if rule is None:
            for cls in panels:
                orig = record_original_category(cls)
                if is_panel_hidden(cls):
                    stats["restored"] += 1
                regular_visible.append((cls, orig))
            continue

        if rule.hidden:
            for cls in panels:
                if _hide_root_panel(cls, children_map):
                    stats["hidden"] += 1
                else:
                    stats["errors"] += 1
            continue

        # Determine target category
        if rule.pinned and prefs.pin_mode == "PINNED_TAB":
            target_cat = pinned_tab_name
        else:
            target_cat = rule.target_tab.strip() or source_tab

        for cls in panels:
            was_hidden = is_panel_hidden(cls)
            cur_cat = getattr(cls, "bl_category", "") or "Misc"
            if was_hidden:
                stats["restored"] += 1
            elif cur_cat != target_cat:
                stats["moved"] += 1

            if float_pinned and rule.pinned:
                pinned_visible.append((cls, target_cat))
            else:
                regular_visible.append((cls, target_cat))

    # Build desired visible panel order so ↑/↓ manual ordering works in every pin_mode
    ordered: list[tuple[type, str]] = []
    # Keep our Organizer tab pinned at the top of managed tabs when enabled
    organizer_cls = getattr(bpy.types, "NPANEL_PT_organizer_main", None)
    if (
        organizer_cls is not None
        and getattr(prefs, "show_npanel_tab", True)
        and _is_registered(organizer_cls)
    ):
        ordered.append((organizer_cls, getattr(organizer_cls, "bl_category", "Organizer")))

    ordered.extend(pinned_visible)
    ordered.extend(regular_visible)

    # Only unregister/re-register visible panels when categories, visibility, or order actually changed
    any_panel_changed = any(
        is_panel_hidden(cls) or (getattr(cls, "bl_category", "") or "Misc") != target_cat
        for cls, target_cat in ordered
    )
    if force:
        needs_reorder = any_panel_changed or _has_npanel_customizations(prefs, discovered, ordered_sources)
    elif _LAST_APPLIED_ORDER is None:
        needs_reorder = any_panel_changed or _has_npanel_customizations(prefs, discovered, ordered_sources)
    else:
        needs_reorder = any_panel_changed or ordered != _LAST_APPLIED_ORDER

    if ordered and needs_reorder:
        _, reorder_errors = _reorder_visible_panels(ordered, children_map)
        stats["errors"] += reorder_errors
        if pinned_visible and stats["moved"] == 0:
            stats["moved"] = len(pinned_visible)
        _LAST_APPLIED_ORDER = list(ordered)

    tag_view3d_redraw()
    return stats


def reset_all_panels() -> int:
    """Restore every tracked panel to its original bl_category and restore hidden polls."""
    global _LAST_APPLIED_ORDER
    _LAST_APPLIED_ORDER = None
    invalidate_panel_cache()
    all_panels = _all_known_view3d_panels()
    children_map = _build_children_map(all_panels)
    restored = 0

    for cls in list(_HIDDEN_POLLS.keys()):
        if not _is_registered(cls):
            _restore_poll(cls)
            _restore_panel_order(cls)
            continue
        _restore_panel_order(cls)
        orig_cat = _ORIGINAL_CATEGORIES.get(cls, getattr(cls, "bl_category", "") or "Misc")
        if _reregister_with_rollback(cls, children_map, new_category=orig_cat, hide=False):
            restored += 1

    for cls in list(_ORIGINAL_ORDERS.keys()):
        if not _is_registered(cls):
            _restore_panel_order(cls)
            continue
        _restore_panel_order(cls)
        orig_cat = _ORIGINAL_CATEGORIES.get(cls, getattr(cls, "bl_category", "") or "Misc")
        if _reregister_with_rollback(cls, children_map, new_category=orig_cat):
            restored += 1

    for cls, orig_cat in list(_ORIGINAL_CATEGORIES.items()):
        if not _is_registered(cls):
            continue
        cur_cat = getattr(cls, "bl_category", "") or "Misc"
        if cur_cat != orig_cat:
            if _set_panel_category(cls, orig_cat, children_map):
                restored += 1

    tag_view3d_redraw()
    return restored


def tag_view3d_redraw() -> None:
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for window in wm.windows:
        screen = window.screen
        if screen is None:
            continue
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()
