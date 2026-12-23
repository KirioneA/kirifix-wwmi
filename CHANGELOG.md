# Changelog

## 0.4.3 — Incomplete dHash conversion

- Mods whose texture overrides Moonholder CLI converts to dHash filters only in part are repaired without the conversion and keep their RabbitFX texture bindings. Version 0.4.2 left such mods with wrong textures, for example a purple face.
- Mods that 0.4.2 left in this state are restored from its backup on the first run and repaired again. Mods edited after that run are left as they are.
- Check for a newer KiriFix version at most once per day and show a link to the download page. Nothing is downloaded or installed automatically.
- Recheck all enabled mods on the first run after upgrading.

## 0.4.2 — Moonholder CLI 4.0.0

- Run official Moonholder CLI 4.0.0, required by the repair database for game version 4.0.
- Accept the new database format. Versions 0.4.0 and 0.4.1 rejected it and kept using the old cached database, or stopped on a fresh install.
- Texture overrides are converted to XXMI dHash filters, as Moonholder CLI 4.0.0 does by default. This repairs textures that changed in game version 4.0 and that hash replacement alone does not fix. Needs XXMI Libs 1.3.3 or newer: update XXMI Launcher before running.
- Remove older Moonholder CLI files left in the KiriFix folder by previous versions.
- Recheck all enabled mods on the first run after upgrading.

## 0.4.1 — Moonholder CLI 3.8.0

- Run official Moonholder CLI 3.8.0, matching the minimum version required by the current repair database.
- Recheck all enabled mods on the first run after upgrading.

## 0.4.0 — Direct Python launcher

- Launch the readable `kirifix.py` directly with the bundled portable Python runtime.
- Write console logs and shareable support reports directly from Python.
- Recheck all enabled mods on the first run after upgrading KiriFix and explain the cache reset in the support report.

## 0.3.4 — Legacy texture compatibility and shareable support logs

- Repair recognized legacy hair and outfit texture layouts while preserving supported outfit toggles.
- Save a shareable summary of the latest run to `logs/KiriFix-support.txt`, with repair counts and neutral path errors.
- Keep Windows account and computer names, local paths, mod names and raw error output out of the shareable summary.

## 0.3.3 — Rover eye and conditional texture repairs

- Repair legacy female Rover eye shape keys after Moonholder when the batch signature matches.
- Restore conditional RabbitFX Materialmap bindings when texture branches match and the resources are available.
- Refresh the repair cache on the first run after updating.

## 0.3.0 — Model repairs and fast repeat runs

- Run official Moonholder CLI 3.7.0 on temporary copies before RabbitFX texture processing.
- Download the CLI separately and verify its pinned SHA-256 before execution.
- Back up changed INIs and binary buffers, with checksummed rollback for added resources.
- Skip incomplete mods without blocking other complete mod folders.
- Show processing progress, elapsed time and per-stage timings.
- Cache successful processing and stage only changed mods and required dependencies.
- Check database updates once per day, with conditional requests and validated offline fallback.
- Invalidate matching character caches for changed rules; retain conservative shared-rule checks.
- Preserve Unicode mod paths in console output and logs.

## 0.2.4 — Unicode output

- Force UTF-8 for Python output and PowerShell decoding, including isolated Python launches.
- Preserve Chinese, Cyrillic and emoji mod paths in launch logs.
- Restore the previous console output encoding when the launcher exits.
- Add a regression test using a legacy Windows console encoding.

## 0.2.3 — Contained installation

- Package the CMD and documentation inside one `KiriFix-WWMI` folder.
- Scan the parent Mods folder when the CMD is inside `KiriFix-WWMI`.
- Support moving the CMD into Mods while retaining the same service folder.
- Keep the last three launch logs under `KiriFix-WWMI/logs`.
- Stop with a yellow, logged placement warning when WWMI mods cannot be detected.
- Exclude current and legacy service directories from scanning.

## 0.2.2 — Local Mods folder

- Use the CMD's containing folder as the default repair target.
- Group logs, backups, reports, database cache and runtime files under `KiriFix-WWMI-Logs`.
- Exclude `KiriFix-WWMI-Logs` from mod scanning.
- Keep explicit drag-and-drop folder selection and the 0.2.1 launcher protections.
- Preserve old service folders and backups without automatic migration.

## 0.2.1 — Security hardening

- Run Python probes and the embedded helper in isolated mode.
- Reject linked service paths before writing runtime files, logs or cached data.
- Block concurrent CMD instances in the same Windows session.
- Add three Windows integration tests covering module substitution, junction paths and concurrent launches.

## 0.2.0 — Experimental

- Adopted the KiriFix WWMI project name.
- Combined database download, scan and application into one CMD launcher.
- Added output and error logging for the last three launches.
- Retained byte backups, recovery journals, checksum checks and rollback.
- Preserved existing RabbitFX logic and skipped ambiguous texture assignments.
- Added English-only documentation and removed code comments.
- Kept RabbitFX and the upstream database outside release archives.
