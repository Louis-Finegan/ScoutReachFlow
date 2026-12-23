"""Explicit local email attachments. Documents are never sent to model APIs."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

from .core import WorkflowError

MAX_FILES = 5
MAX_TOTAL_BYTES = 10 * 1024 * 1024
CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def validate_filenames(names):
    if not isinstance(names, list) or len(names) > MAX_FILES:
        raise WorkflowError("delivery.attachments must be a list of at most five filenames.")
    seen = set()
    reserved = {"CON", "PRN", "AUX", "NUL"} | {f"{prefix}{n}" for prefix in ("COM", "LPT") for n in range(1, 10)}
    for name in names:
        if (not isinstance(name, str) or not name or len(name) > 180
                or name != name.strip() or name.startswith(".") or name.endswith(".")
                or any(ord(char) < 32 or ord(char) == 127 or char in '/\\:*?"<>|' for char in name)
                or name.split(".", 1)[0].upper() in reserved):
            raise WorkflowError("Use plain filenames in delivery.attachments, without paths or control characters.")
        if Path(name).suffix.lower() not in CONTENT_TYPES:
            raise WorkflowError("Attachments support PDF, DOCX, TXT, PNG and JPG/JPEG files.")
        if name.casefold() in seen:
            raise WorkflowError("Attachment filenames must be unique, ignoring case.")
        seen.add(name.casefold())
    return names


def load_attachments(config, kind="initial"):
    """Capture bounded bytes once, relative to the config rather than the shell cwd."""
    names = validate_filenames(config["delivery"].get("attachments", [])) if kind == "initial" else []
    if not names:
        return []
    if "_config_directory" not in config:
        raise WorkflowError("Load the campaign with load_config before using attachments.")
    try:
        root = Path(config["_config_directory"]).resolve(strict=True)
        directory = root / "attachments"
        if directory.is_symlink() or directory.resolve(strict=True).parent != root or not directory.is_dir():
            raise OSError("Unsafe attachment directory")
    except (OSError, RuntimeError):
        raise WorkflowError("Create a regular attachments folder beside your campaign config; symlinks are unsupported.") from None
    result, total = [], 0
    for name in names:
        path = directory / name
        try:
            if path.is_symlink() or path.resolve(strict=True).parent != directory:
                raise OSError("Unsafe attachment path")
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(path, flags), "rb") as handle:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise OSError("Not a regular file")
                if info.st_size > MAX_TOTAL_BYTES - total:
                    raise WorkflowError("Attachments exceed the combined 10 MiB size limit.")
                data = handle.read(MAX_TOTAL_BYTES - total + 1)
        except (OSError, RuntimeError):
            raise WorkflowError(f"Attachment {name} is missing, unreadable or not a regular local file.") from None
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise WorkflowError("Attachments exceed the combined 10 MiB size limit.")
        if not data:
            raise WorkflowError(f"Attachment {name} is empty.")
        result.append({"filename": name, "content_type": CONTENT_TYPES[path.suffix.lower()], "data": data})
    return result


def attachment_manifest(attachments):
    return [{"filename": item["filename"], "content_type": item["content_type"],
             "size_bytes": len(item["data"]), "sha256": hashlib.sha256(item["data"]).hexdigest()}
            for item in attachments]


def check_attachments(config, row, attachments):
    expected_names = validate_filenames(config["delivery"].get("attachments", [])) if row["kind"] == "initial" else []
    if ([item["filename"] for item in attachments] != expected_names
            or attachment_manifest(attachments) != json.loads(row["attachments"])):
        raise WorkflowError("Attachments changed; run research with --refresh and review the current draft.")


def prepare_attachments(config, row):
    attachments = load_attachments(config, row["kind"])
    check_attachments(config, row, attachments)
    return attachments
