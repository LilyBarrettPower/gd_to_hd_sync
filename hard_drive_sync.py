from datetime import datetime
import os
import shutil
import csv
import json
import time

# =========================
# Configuration
# =========================
google_drive_data_path = r"G:/.shortcut-targets-by-id/152rAPg1JUpDSgFGEq1uAgFpLSlIjKAgU/JMMS Raceteam/Current Data"
google_drive_video_path = r"G:/.shortcut-targets-by-id/152rAPg1JUpDSgFGEq1uAgFpLSlIjKAgU/JMMS Raceteam/Current Video"

hard_drive_data_path = r"D:/JMMS Raceteam/Data"
hard_drive_video_path = r"D:/JMMS Raceteam/Video"

sync_date_file = "sync_start_date.txt"  # File to store last sync date

# What to run
SYNC_VIDEO = True           # True = do Video; False = do Data
CONTINUE_VIDEO = False       # True = resume from last checkpoint for Video
VIDEO_MANIFEST = "video_manifest.csv"
VIDEO_STATE = "video_state.json"
SAVE_EVERY = 50             # checkpoint every N processed entries
RETRY_COUNT = 5
RETRY_SLEEP = 2.0  # seconds


# =========================
# Utilities
# =========================
def log_message(message: str) -> None:
    """Log a message to the console (and optionally to a file later)."""
    print(message, flush=True)


def is_hard_drive_connected() -> bool:
    """Check if the master hard drive root folders exist."""
    need = [hard_drive_data_path] if not SYNC_VIDEO else [hard_drive_video_path]
    return all(os.path.exists(p) for p in need)


def win_long_path(p: str) -> str:
    """Enable long-path handling on Windows."""
    if os.name == "nt":
        p = os.path.normpath(p)
        if not p.startswith("\\\\?\\"):
            if p.startswith("\\\\"):  # UNC
                p = "\\\\?\\UNC\\" + p.lstrip("\\")
            else:
                p = "\\\\?\\" + p
    return p


def scandir_retry(path: str):
    """os.scandir with retries for transient Drive issues."""
    last_err = None
    lp = win_long_path(path)
    for _ in range(RETRY_COUNT):
        try:
            return os.scandir(lp)
        except OSError as e:
            last_err = e
            if getattr(e, "winerror", None) in (433, 3, 21):  # device/path not ready
                time.sleep(RETRY_SLEEP)
                continue
            break
    raise last_err


def should_copy_file(src_path: str, dest_path: str) -> bool:
    """
    Copy if destination does not exist OR source is newer than destination.
    This keeps your HD extras intact and avoids overwriting newer local files.
    """
    if not os.path.exists(win_long_path(dest_path)):
        return True
    try:
        src_mtime = os.path.getmtime(win_long_path(src_path))
        dst_mtime = os.path.getmtime(win_long_path(dest_path))
        return src_mtime > dst_mtime
    except OSError:
        return True


def safe_copy2(src_path: str, dest_path: str) -> None:
    """
    Copy to a temp .part then atomically rename to final path.
    Avoids leaving half-copied files if interrupted.
    """
    os.makedirs(win_long_path(os.path.dirname(dest_path)), exist_ok=True)
    tmp_path = dest_path + ".part"
    tmp_lp = win_long_path(tmp_path)
    dst_lp = win_long_path(dest_path)
    if os.path.exists(tmp_lp):
        try:
            os.remove(tmp_lp)
        except OSError:
            pass
    shutil.copy2(win_long_path(src_path), tmp_lp)
    os.replace(tmp_lp, dst_lp)


def scan_and_copy(src: str, dest: str) -> list[str]:
    """Recursively scan and copy only newly added or updated files (non-resume mode)."""
    copied_files: list[str] = []

    if not os.path.exists(win_long_path(src)):
        log_message(f"Source path does not exist, skipping: {src}")
        return copied_files

    log_message(f"Scanning folder: {src}")

    try:
        with scandir_retry(src) as entries:
            # sort entries for deterministic order
            entries = sorted(list(entries), key=lambda e: e.name.lower())
            for entry in entries:
                src_path = os.path.join(src, entry.name)
                dest_path = os.path.join(dest, entry.name)

                if entry.is_dir(follow_symlinks=False):
                    os.makedirs(win_long_path(dest_path), exist_ok=True)
                    copied_files.extend(scan_and_copy(src_path, dest_path))

                elif entry.is_file(follow_symlinks=False):
                    if should_copy_file(src_path, dest_path):
                        try:
                            safe_copy2(src_path, dest_path)
                            log_message(f"Copied: {src_path} -> {dest_path}")
                            copied_files.append(src_path)
                        except Exception as e:
                            log_message(f"ERROR copying {src_path} -> {dest_path}: {e}")
                    else:
                        log_message(f"Up-to-date, skipped: {src_path}")
                # If it’s a symlink or other type, skip silently
    except OSError as e:
        log_message(f"Skipping folder due to error: {src}  (winerror={getattr(e, 'winerror', None)} message={e})")

    return copied_files


# =========================
# Video resume helpers
# =========================
def build_video_manifest(src_root: str, manifest_csv: str) -> int:
    """Create a CSV of all video files (relative paths)."""
    log_message(f"Building video manifest from: {src_root}")
    count = 0
    with open(manifest_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rel_path"])
        # iterative DFS to avoid deep recursion issues
        stack = [src_root]
        while stack:
            cur = stack.pop()
            try:
                with scandir_retry(cur) as it:
                    items = sorted(list(it), key=lambda e: e.name.lower())
                    for entry in items:
                        sp = os.path.join(cur, entry.name)
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(sp)
                        elif entry.is_file(follow_symlinks=False):
                            rel = os.path.relpath(sp, src_root).replace("\\", "/")
                            w.writerow([rel])
                            count += 1
            except OSError as e:
                log_message(f"Skipping folder during manifest build: {cur} (winerror={getattr(e,'winerror',None)} msg={e})")
    log_message(f"Manifest written: {manifest_csv} ({count} files)")
    return count


def load_video_manifest(manifest_csv: str) -> list[str]:
    files = []
    with open(manifest_csv, "r", encoding="utf-8") as f:
        r = csv.DictReader(f)
        for row in r:
            files.append(row["rel_path"])
    return files


def load_video_state(state_json: str) -> dict:
    if not os.path.exists(state_json):
        return {"next_index": 0, "completed": False, "created": datetime.now().isoformat()}
    with open(state_json, "r", encoding="utf-8") as f:
        return json.load(f)


def save_video_state(state_json: str, state: dict) -> None:
    with open(state_json, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def sync_video_with_resume(src_root: str, dst_root: str) -> int:
    """
    Copy videos based on a manifest and a resumeable index.
    Returns the number of files copied/updated this run.
    """
    if not os.path.exists(VIDEO_MANIFEST):
        build_video_manifest(src_root, VIDEO_MANIFEST)

    manifest = load_video_manifest(VIDEO_MANIFEST)
    total = len(manifest)
    if total == 0:
        log_message("No files found in video manifest.")
        return 0

    state = load_video_state(VIDEO_STATE)
    start_index = state.get("next_index", 0)

    # If not continuing, reset to 0
    if not CONTINUE_VIDEO:
        start_index = 0
        state["next_index"] = 0
        state["completed"] = False
        save_video_state(VIDEO_STATE, state)
        log_message("Starting fresh video sync (CONTINUE_VIDEO=False)")

    if start_index >= total:
        log_message("Video state indicates all files already processed.")
        log_message("Finished syncing entire drive ✅")
        state["completed"] = True
        save_video_state(VIDEO_STATE, state)
        return 0

    log_message(f"Resumable video sync starting @ index {start_index} of {total}")

    copied = 0
    errors = 0
    i = start_index

    while i < total:
        rel = manifest[i]
        src = os.path.join(src_root, rel.replace("/", os.sep))
        dst = os.path.join(dst_root, rel.replace("/", os.sep))
        try:
            if should_copy_file(src, dst):
                safe_copy2(src, dst)
                log_message(f"[{i+1}/{total}] Copied: {rel}")
                copied += 1
            # else: up-to-date, silently move on (keeps logs smaller)
        except Exception as e:
            log_message(f"[{i+1}/{total}] ERROR {rel}: {e}")
            errors += 1

        i += 1

        # checkpoint
        if (copied + errors) % SAVE_EVERY == 0:
            state["next_index"] = i
            state["completed"] = (i >= total)
            save_video_state(VIDEO_STATE, state)

    # final checkpoint
    state["next_index"] = i
    state["completed"] = True
    state["finished"] = datetime.now().isoformat()
    save_video_state(VIDEO_STATE, state)

    log_message("Finished syncing entire drive ✅")
    return copied


# =========================
# Main
# =========================
if __name__ == "__main__":
    # Load sync start date (kept for reference/logging; not used for copy gate)
    if os.path.exists(sync_date_file):
        with open(sync_date_file, "r") as f:
            try:
                sync_start_date = datetime.fromisoformat(f.read().strip())
            except Exception:
                sync_start_date = datetime(2024, 11, 20)
    else:
        sync_start_date = datetime(2024, 11, 20)

    if is_hard_drive_connected():
        log_message("Hard drive connected. Starting sync...")

        data_copied_files = []
        video_copied_files_count = 0

        if SYNC_VIDEO:
            log_message("Syncing Video (resume enabled)...")
            video_copied_files_count = sync_video_with_resume(google_drive_video_path, hard_drive_video_path)
        else:
            log_message("Data sync only (video disabled)")
            data_copied_files = scan_and_copy(google_drive_data_path, hard_drive_data_path)

        # Summary
        log_message("\nSync Summary:")
        log_message(f"Data files copied/updated: {len(data_copied_files)}")
        if SYNC_VIDEO:
            log_message(f"Video files copied/updated (this run): {video_copied_files_count}")
        else:
            log_message("Video sync: SKIPPED (set SYNC_VIDEO = True to enable)")

        # Update sync_start_date for your records
        sync_start_date = datetime.now()
        with open(sync_date_file, "w") as f:
            f.write(sync_start_date.isoformat())
        log_message(f"Sync start date updated to: {sync_start_date}")

        log_message("Sync complete!")
    else:
        log_message("Hard drive not connected (or expected folders missing). Please connect and try again.")
