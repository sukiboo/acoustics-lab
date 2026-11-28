from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys

from acoustics.constants import MAX_SYSTEM_VOLUME, SUBPROCESS_TIMEOUT_SECONDS
from acoustics import storage


def output_state(snapshot):
    try:
        fields = dict(item.strip().split(":", 1) for item in snapshot["value"].split(","))
        volume = int(fields["output volume"])
        muted = fields["output muted"].strip()
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError(f"Cannot read original output volume/mute state: {snapshot}") from error
    if not 0 <= volume <= MAX_SYSTEM_VOLUME or muted not in ("true", "false"):
        raise RuntimeError(f"Invalid output volume/mute state: {snapshot}")
    return {"volume": volume, "muted": muted == "true"}


def require_default_output(audio):
    import sounddevice as sd

    current = sd.query_devices(kind="output")
    host = sd.query_hostapis(current["hostapi"])["name"]
    if current["name"] != audio.output_device or host != audio.host_api:
        raise RuntimeError(
            "System default output does not match the selected speaker; "
            "refusing to change volume on a different device. "
            f"Expected {audio.output_device!r}, found {current['name']!r}."
        )


def set_output_state(volume, muted):
    if sys.platform != "darwin":
        raise RuntimeError("Automatic volume management requires macOS")
    if type(volume) is not int or not 0 <= volume <= MAX_SYSTEM_VOLUME or type(muted) is not bool:
        raise ValueError("Invalid output volume or mute state")
    level = f"set volume output volume {volume}"
    mute = "set volume with output muted" if muted else "set volume without output muted"
    # Mute before changing the level, then reapply: setting volume can unmute macOS.
    script = "\n".join((mute, level, mute) if muted else (level, mute))
    subprocess.run(
        ["osascript", "-e", script], capture_output=True, text=True,
        check=True, timeout=SUBPROCESS_TIMEOUT_SECONDS,
    )


@contextmanager
def managed_volume(target: int, audio, path: Path):
    require_default_output(audio)
    original_snapshot = storage.volume_snapshot()
    original = output_state(original_snapshot)
    requested = {"volume": target, "muted": False}
    report = {
        "original": original,
        "original_snapshot": original_snapshot,
        "requested": requested,
        "test_snapshot": None,
        "restored_snapshot": None,
        "restoration_verified": False,
        "operation_error": None,
        "cleanup_errors": [],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    storage.write_json(path, report)
    try:
        set_output_state(**requested)
        report["test_snapshot"] = storage.volume_snapshot()
        if output_state(report["test_snapshot"]) != requested:
            raise RuntimeError("Test volume/mute verification failed; playback will not start")
        storage.write_json(path, report, replace=True)
        yield report
    except BaseException as error:
        report["operation_error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        # Restoration must still run if applying the test level only partly succeeded.
        try:
            require_default_output(audio)
            set_output_state(**original)
            report["restored_snapshot"] = storage.volume_snapshot()
            if output_state(report["restored_snapshot"]) != original:
                raise RuntimeError("Restored output volume/mute does not match the original state")
            report["restoration_verified"] = True
        except Exception as error:
            report["cleanup_errors"].append(f"Restoration failed: {type(error).__name__}: {error}")
        try:
            storage.write_json(path, report, replace=True)
        except Exception as error:
            report["cleanup_errors"].append(f"Cannot save volume audit: {type(error).__name__}: {error}")
        if report["cleanup_errors"]:
            raise RuntimeError(
                f"Volume cleanup requires attention ({path}); original state: {original}. "
                + "; ".join(report["cleanup_errors"])
            )
