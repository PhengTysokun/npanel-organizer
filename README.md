# N-Panel Organizer

A Blender 4.2+ extension that cleans up the 3D Viewport **N-Panel (sidebar)**: pin, reorder, rename, merge and safely hide add-on tabs, save one-click **Workflow Profiles**, and jump straight to any panel from a searchable **Quick Launcher** (`Alt+Shift+N`).

## Features

- **Pin to Top / Custom Ordering** – Pin favorite tabs to the top of the N-Panel (or merge all pinned tabs into one) and use ↑/↓ in the rules list to set the exact tab order.
- **Rename & Merge** – Give a tab a *Target Tab* name to rename it, or give several tabs the same target to group them into one clean category.
- **Safe, Non-Destructive Hiding** – Hidden tabs are hidden by overriding `poll()` while the panel class stays registered. The original `bl_category`, `bl_order` and `poll` are tracked and restored by **Restore**, or automatically when the add-on is disabled.
- **Protected Built-in Tabs** – Blender's own N-Panel tabs (`Item`, `Tool`, `View`, and version-specific tabs such as `Animation` in Blender 5.x) are detected from Blender's `bl_ui` panels and excluded by default.
- **Workflow Profiles** – Save the current tab setup as a named preset and apply it with one click. A profile can be linked to a Blender Workspace so it is applied automatically when you switch to that workspace.
- **Quick Launcher (`Alt+Shift+N`, `N-Tabs` header button, or the Organizer tab)** – A popup that searches tabs *and* panels, lists pinned panels, opens a panel as a popover under your cursor, and includes a **Quick Curate** mode to pin/hide tabs on the fly.
- **Searchable Rule Lists** – Filter the tabs list in both the Organizer N-Panel tab and the add-on preferences.
- **JSON Export / Import** – Back up or share rules and profiles as a `.json` file.
- **Customizable Shortcut** – Rebind `Alt+Shift+N` in Preferences → Add-ons → N-Panel Organizer.

## Requirements

- **Blender 4.2 or newer** (validated with Blender 4.5 LTS, 5.1 and 5.3).
- Works with any add-on that adds panels to the 3D Viewport sidebar (`bl_space_type = 'VIEW_3D'`, `bl_region_type = 'UI'`).

## Installation

### From a release ZIP (recommended)

1. Download `npanel_organizer-0.3.1.zip` from the repository's **Releases** page.
2. In Blender open **Edit → Preferences → Get Extensions** (or **Add-ons** on 4.2).
3. Click the **⌄** menu in the top-right corner → **Install from Disk...**
4. Select the ZIP file. Blender installs and enables the extension.
5. Open the **Organizer** tab in the 3D Viewport N-Panel (or **Preferences → Add-ons → N-Panel Organizer**) and click **Scan**. Changes apply automatically as you edit rules.

### From source

Copy/clone this folder as `npanel_organizer` into Blender's add-ons directory:

- Windows: `%APPDATA%\Blender Foundation\Blender\<version>\scripts\addons\npanel_organizer`
- macOS: `~/Library/Application Support/Blender/<version>/scripts/addons/npanel_organizer`
- Linux: `~/.config/blender/<version>/scripts/addons/npanel_organizer`

Then enable **N-Panel Organizer** in Preferences → Add-ons. You can also build an installable ZIP from the source folder with Blender's CLI:

```bash
blender --command extension build --source-dir . --output-filepath ../npanel_organizer.zip
```

## Quick Start (60 seconds)

1. **Install & enable** the extension (see above) and open the 3D Viewport sidebar with `N`.
2. Open the **Organizer** tab and click **Scan** – every add-on N-Panel tab appears in the list.
3. **Clean up the sidebar:**
   - Click the hide icon on tabs you never use (e.g. keep only 3–4 tabs).
   - Click the pin icon on the tabs you use most – they float to the top (or use ↑/↓ for the exact order).
   - To rename or group tabs, select a row and type a **Merge/Rename** name. Several tabs with the same name are merged into one category.
4. **Jump to any panel fast:** press `Alt+Shift+N` (or click **N-Tabs** in the 3D View header), type a few letters, and click the panel – it opens right under your cursor without opening the sidebar.
5. **Save the layout:** type a name under **Workflow Profiles** and press **+**. Click a profile to switch layouts in one click, or link it to the current Workspace so it applies automatically when you switch workspaces.
6. Made a mistake? **Restore** puts every tab back exactly as it was; your saved rules stay intact.

> Tip: Hidden tabs are skipped by the Quick Launcher – use the wrench icon inside the launcher (Quick Curate) or the hide icon in the rules list to bring them back.

## Usage

- **Organizer tab (3D Viewport → N-Panel)** – Quick Launcher button, `Scan` (detects newly loaded add-ons and re-applies saved rules), `Apply` (force re-apply), `Restore` (temporarily restore live tabs to default, rules are kept), Workflow Profiles, and the searchable tab rules list.
- **Tab rules list** – Each row has a pin toggle and a hide toggle. Select a row to rename/merge it with the **Merge/Rename** field and to open its panels directly from the **Open:** list. Use the ↑/↓ buttons to reorder tabs.
- **Pin behavior** – Choose in Preferences or the Organizer tab:
  - *Move Pinned Tabs to Top of N-Panel* (default)
  - *Merge Pinned into One Tab at Top* (customizable tab name)
  - *Quick Launcher Favorites Only* (do not change the N-Panel, only the launcher)
- **Quick Launcher** – Press `Alt+Shift+N` in the 3D Viewport (or click `N-Tabs` in the header). Type to filter tabs/panels, click a pinned panel to open it, click a tab with multiple panels to expand it, or click the wrench icon to pin/hide tabs directly.
- **Preferences** – **Edit → Preferences → Add-ons → N-Panel Organizer** for startup auto-apply, built-in tab protection, Quick Launcher/header button visibility, keymap, profiles, and JSON import/export.

## How it works

N-Panel Organizer never edits other add-ons' files. At runtime it:

1. Discovers registered 3D Viewport `Panel` classes and remembers each panel's original `bl_category` and `bl_order`.
2. Applies renames/merges by changing `bl_category`, hides tabs by replacing `poll()` with a method that returns `False`, and applies ordering by re-registering the affected panels in the desired order with increasing `bl_order` values.
3. Re-registers panels with rollback on failure, and restores every tracked panel when you press **Restore** or when the add-on is disabled/uninstalled.

## Notes and limitations

- A Workflow Profile snapshot also stores the `Protect Built-in Tabs` flag and pin mode; loading an old profile may change those settings.
- Switching to a workspace that has no linked profile keeps the currently applied layout (no implicit reset).
- Add-ons enabled *after* Blender has started are not detected until you click **Scan** or **Apply**.
- Hidden tabs are intentionally not listed in the Quick Launcher; use **Quick Curate** (wrench icon) to unhide them.
- Untick **Protect Built-in Tabs** only if you really want to rename/hide Blender's own `Item`, `Tool`, `View`, etc. tabs.

## Changelog

### 0.3.1
- Detect Blender's built-in N-Panel tabs dynamically from `bl_ui` panels (fixes the new `Animation` tab in Blender 5.x, which was previously treated as an add-on tab).
- Fixed stale cache in the sidebar "Open:" list when toggling built-in tab protection.
- Hardened JSON import / profile loading against malformed data (no crash, no accidental rule wipe on export/import).
- `Scan` now also applies saved rules to newly detected tabs; added explicit **Apply** buttons.
- Preferences tab list now has a search box; move up/down respects active filters.
- Deleting a profile now asks for confirmation; export errors are reported instead of raising.
- Quick Launcher popup re-open resolves a fresh window/area/region (safer after popup close) and no longer stacks timers.
- "Clean Unloaded Tabs" keeps rules for protected built-in tabs and labels them `(protected)`.
- Quick Launcher search also matches a tab's original name after renaming/merging.

### 0.3.0
- Initial public structure: pin/order/merge/hide rules, Workflow Profiles with workspace auto-switching, Quick Launcher, JSON export/import.

## License

Licensed under the **GNU General Public License v3.0 or later** (`GPL-3.0-or-later`). See [LICENSE](LICENSE) for the full text.

## Contributing

Issues and pull requests are welcome. Please include your Blender version and, if relevant, the add-ons whose tabs are not behaving as expected.

