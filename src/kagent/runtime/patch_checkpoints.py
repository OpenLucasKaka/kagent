"""Own signed patch checkpoints and transactional revert state."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from kagent.runtime.file_transaction import (
    TextFileState,
    capture_text_states,
    commit_text_changes,
    validate_workspace_targets,
    workspace_transaction,
)
from kagent.utils.paths import kagent_state_path

DIRECTORY_MODE = 0o700
FILE_MODE = 0o600
MANIFEST_VERSION = 1
_SIGNING_KEY_NAME = ".checkpoint-signing-key"
_CHECKPOINT_ID_PATTERN = re.compile(r"^\d{8}T\d{6}\.\d{6}Z-[0-9a-f]{12}$")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def new_checkpoint_id() -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    return f"{timestamp}-{secrets.token_hex(6)}"


def validate_checkpoint_id(checkpoint_id: str) -> None:
    if not isinstance(checkpoint_id, str) or not _CHECKPOINT_ID_PATTERN.fullmatch(checkpoint_id):
        raise ValueError("invalid checkpoint_id")


def resolve_checkpoint_target(workspace_root: Path, relative_path: Any) -> Path:
    if not isinstance(relative_path, str):
        raise ValueError("checkpoint manifest is invalid")
    candidate = Path(relative_path)
    if candidate.is_absolute() or any(part in {"", ".", ".."} for part in candidate.parts):
        raise ValueError("checkpoint path must stay inside the workspace")
    target = workspace_root.joinpath(*candidate.parts)
    try:
        target.relative_to(workspace_root)
    except ValueError as exc:
        raise ValueError("checkpoint path must stay inside the workspace") from exc
    return target


def ensure_store_layout(
    state_root: Path,
    workspace_directory: Path,
    checkpoint_directory: Path,
) -> None:
    reject_existing_symlink_chain(state_root)
    directories = (
        state_root,
        workspace_directory,
        workspace_directory / "checkpoints",
        checkpoint_directory,
    )
    for directory in directories:
        if directory.exists() and directory.is_symlink():
            raise ValueError("checkpoint path must not contain symlinks")
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(DIRECTORY_MODE)


def reject_existing_symlink_chain(path: Path) -> None:
    absolute_path = path.absolute()
    current = Path(absolute_path.anchor)
    for part in absolute_path.parts[1:]:
        current = current / part
        if current.exists() and current.is_symlink():
            raise ValueError("checkpoint path must not contain symlinks")


def reject_symlink(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("checkpoint path must not contain symlinks")


def remove_checkpoint_directory(checkpoint_directory: Path) -> None:
    reject_symlink(checkpoint_directory)
    for path in checkpoint_directory.iterdir():
        reject_symlink(path)
        if not path.is_file():
            raise ValueError("checkpoint directory contains an unexpected entry")
        path.unlink()
    checkpoint_directory.rmdir()


def atomic_write_text(target: Path, content: str) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=target.parent,
    )
    temporary_path = Path(temporary_name)
    try:
        os.chmod(temporary_path, FILE_MODE)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = -1
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(target)
        _fsync_directory(target.parent)
    except Exception:
        if descriptor != -1:
            os.close(descriptor)
        temporary_path.unlink(missing_ok=True)
        raise


def write_signed_manifest(
    target: Path,
    manifest: dict[str, Any],
    state_root: Path,
) -> None:
    signing_key = load_or_create_signing_key(state_root)
    atomic_write_text(
        target,
        json.dumps(
            signed_manifest_payload(manifest, signing_key),
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    )


def read_signed_manifest(
    manifest_path: Path,
    state_root: Path,
    checkpoint_id: str,
) -> dict[str, Any]:
    try:
        envelope = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("checkpoint manifest is invalid") from exc
    if (
        not isinstance(envelope, dict)
        or set(envelope) != {"manifest", "hmac_sha256"}
        or not isinstance(envelope["manifest"], dict)
        or not isinstance(envelope["hmac_sha256"], str)
    ):
        raise ValueError("checkpoint manifest is invalid")
    manifest = envelope["manifest"]
    expected_hmac = _manifest_hmac(manifest, read_signing_key(state_root))
    if not hmac.compare_digest(envelope["hmac_sha256"], expected_hmac):
        raise ValueError("checkpoint manifest integrity check failed")
    _validate_manifest(manifest, checkpoint_id)
    return manifest


def signed_manifest_payload(
    manifest: dict[str, Any],
    signing_key: bytes,
) -> dict[str, Any]:
    return {
        "manifest": manifest,
        "hmac_sha256": _manifest_hmac(manifest, signing_key),
    }


def load_or_create_signing_key(state_root: Path) -> bytes:
    key_path = state_root / _SIGNING_KEY_NAME
    reject_symlink(key_path)
    if key_path.exists():
        return read_signing_key(state_root)
    signing_key = secrets.token_bytes(32)
    try:
        descriptor = os.open(
            key_path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            FILE_MODE,
        )
    except FileExistsError:
        return read_signing_key(state_root)
    try:
        os.write(descriptor, signing_key)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    _fsync_directory(state_root)
    return signing_key


def read_signing_key(state_root: Path) -> bytes:
    key_path = state_root / _SIGNING_KEY_NAME
    reject_existing_symlink_chain(state_root)
    reject_symlink(key_path)
    if not key_path.is_file():
        raise ValueError("checkpoint signing key is missing")
    signing_key = key_path.read_bytes()
    if len(signing_key) != 32:
        raise ValueError("checkpoint signing key is invalid")
    return signing_key


def _manifest_hmac(manifest: dict[str, Any], signing_key: bytes) -> str:
    canonical = json.dumps(
        manifest,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hmac.new(signing_key, canonical, hashlib.sha256).hexdigest()


def _validate_manifest(manifest: Any, checkpoint_id: str) -> None:
    if (
        not isinstance(manifest, dict)
        or manifest.get("version") != MANIFEST_VERSION
        or manifest.get("checkpoint_id") != checkpoint_id
        or manifest.get("status") not in {"prepared", "committed"}
        or not isinstance(manifest.get("created_at"), str)
        or not isinstance(manifest.get("entries"), list)
        or not manifest["entries"]
    ):
        raise ValueError("checkpoint manifest is invalid")
    paths = []
    for entry in manifest["entries"]:
        if not isinstance(entry, dict) or set(entry) != {"path", "before", "after"}:
            raise ValueError("checkpoint manifest is invalid")
        if not isinstance(entry["path"], str):
            raise ValueError("checkpoint manifest is invalid")
        _validate_state(entry["before"])
        _validate_state(entry["after"])
        paths.append(entry["path"])
    if len(paths) != len(set(paths)):
        raise ValueError("checkpoint manifest contains duplicate paths")


def _validate_state(state: Any) -> None:
    if not isinstance(state, dict) or set(state) != {
        "exists",
        "sha256",
        "mode",
        "blob",
    }:
        raise ValueError("checkpoint manifest is invalid")
    exists = state["exists"]
    mode = state["mode"]
    blob = state["blob"]
    sha256 = state["sha256"]
    if not isinstance(exists, bool):
        raise ValueError("checkpoint manifest is invalid")
    if isinstance(mode, bool) or not isinstance(mode, int) or not 0 <= mode <= 0o7777:
        raise ValueError("checkpoint manifest is invalid")
    if not isinstance(blob, str) or not isinstance(sha256, str):
        raise ValueError("checkpoint manifest is invalid")
    if exists:
        if Path(blob).name != blob or not blob or not _SHA256_PATTERN.fullmatch(sha256):
            raise ValueError("checkpoint manifest is invalid")
    elif blob or sha256:
        raise ValueError("checkpoint manifest is invalid")


def _fsync_directory(directory: Path) -> None:
    flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        flags |= os.O_DIRECTORY
    descriptor = os.open(directory, flags)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@dataclass(frozen=True)
class PatchRevert:
    checkpoint_id: str
    expected_current: dict[Path, str | None]
    staged_contents: dict[Path, str | None]
    target_modes: dict[Path, int]


class PatchCheckpointStore:
    def __init__(self, state_root: str | Path) -> None:
        self.state_root = Path(state_root).expanduser()

    @classmethod
    def from_environment(
        cls,
        env: Mapping[str, str] | None = None,
    ) -> "PatchCheckpointStore":
        source = os.environ if env is None else env
        configured = source.get("KAGENT_PATCH_STATE_DIR", "").strip()
        if configured:
            return cls(configured)
        return cls(kagent_state_path("patches", source))

    def prepare(
        self,
        workspace_root: Path,
        before: dict[Path, TextFileState],
        after: dict[Path, str | None],
    ) -> str:
        if set(before) != set(after):
            raise ValueError("checkpoint before and after paths must match")
        workspace_root = workspace_root.resolve()
        checkpoint_id = new_checkpoint_id()
        checkpoint_directory = self._checkpoint_directory(
            workspace_root,
            checkpoint_id,
        )
        ensure_store_layout(
            self.state_root,
            self._workspace_directory(workspace_root),
            checkpoint_directory,
        )
        try:
            entries = []
            for index, target in enumerate(after):
                relative_path = target.relative_to(workspace_root).as_posix()
                before_state = before[target]
                after_content = after[target]
                entries.append(
                    {
                        "path": relative_path,
                        "before": self._write_state(
                            checkpoint_directory,
                            f"before-{index:04d}.txt",
                            before_state.content,
                            before_state.mode,
                        ),
                        "after": self._write_state(
                            checkpoint_directory,
                            f"after-{index:04d}.txt",
                            after_content,
                            before_state.mode if before_state.content is not None else FILE_MODE,
                        ),
                    }
                )
            manifest = {
                "version": MANIFEST_VERSION,
                "checkpoint_id": checkpoint_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "status": "prepared",
                "entries": entries,
            }
            self._write_manifest(checkpoint_directory, manifest)
        except Exception:
            remove_checkpoint_directory(checkpoint_directory)
            raise
        return checkpoint_id

    def mark_committed(self, workspace_root: Path, checkpoint_id: str) -> None:
        checkpoint_directory, manifest = self._load_manifest(
            workspace_root,
            checkpoint_id,
        )
        if manifest.get("status") != "prepared":
            raise ValueError("checkpoint is not prepared")
        manifest["status"] = "committed"
        self._write_manifest(checkpoint_directory, manifest)

    def discard(self, workspace_root: Path, checkpoint_id: str) -> None:
        checkpoint_directory = self._checkpoint_directory(
            workspace_root.resolve(),
            checkpoint_id,
        )
        if not checkpoint_directory.exists():
            return
        remove_checkpoint_directory(checkpoint_directory)

    def history(self, workspace_root: Path, *, limit: int = 20) -> dict[str, Any]:
        if limit < 1:
            raise ValueError("limit must be positive")
        reject_existing_symlink_chain(self.state_root)
        checkpoints_directory = self._workspace_directory(workspace_root.resolve()) / "checkpoints"
        if not checkpoints_directory.exists():
            return {"checkpoints": [], "checkpoint_count": 0}
        reject_symlink(checkpoints_directory)
        checkpoints = []
        for directory in sorted(checkpoints_directory.iterdir(), reverse=True):
            if len(checkpoints) >= limit:
                break
            if directory.is_symlink() or not directory.is_dir():
                continue
            try:
                _, manifest = self._load_manifest(workspace_root, directory.name)
            except ValueError:
                continue
            if manifest.get("status") != "committed":
                continue
            entries = manifest["entries"]
            checkpoints.append(
                {
                    "checkpoint_id": manifest["checkpoint_id"],
                    "created_at": manifest["created_at"],
                    "file_count": len(entries),
                    "paths": [entry["path"] for entry in entries],
                }
            )
        return {"checkpoints": checkpoints, "checkpoint_count": len(checkpoints)}

    def load_revert(self, workspace_root: Path, checkpoint_id: str) -> PatchRevert:
        workspace_root = workspace_root.resolve()
        checkpoint_directory, manifest = self._load_manifest(
            workspace_root,
            checkpoint_id,
        )
        if manifest.get("status") != "committed":
            raise ValueError("checkpoint is not committed")
        return self._revert_from_manifest(
            workspace_root,
            checkpoint_directory,
            manifest,
        )

    def recover_prepared(self, workspace_root: Path) -> int:
        workspace_root = workspace_root.resolve()
        checkpoints_directory = self._workspace_directory(workspace_root) / "checkpoints"
        if not checkpoints_directory.exists():
            return 0
        recovered = 0
        with workspace_transaction(workspace_root):
            for directory in sorted(checkpoints_directory.iterdir()):
                if directory.is_symlink() or not directory.is_dir():
                    continue
                _, manifest = self._load_manifest(workspace_root, directory.name)
                if manifest.get("status") != "prepared":
                    continue
                revert = self._revert_from_manifest(
                    workspace_root,
                    directory,
                    manifest,
                )
                validate_workspace_targets(workspace_root, revert.staged_contents)
                current_states = capture_text_states(revert.staged_contents)
                for target, current_state in current_states.items():
                    allowed_contents = {
                        revert.expected_current[target],
                        revert.staged_contents[target],
                    }
                    if current_state.content not in allowed_contents:
                        relative_path = target.relative_to(workspace_root).as_posix()
                        raise ValueError(f"checkpoint recovery SHA-256 conflict: {relative_path}")
                if any(
                    current_states[target].content != revert.staged_contents[target]
                    for target in revert.staged_contents
                ):
                    commit_text_changes(
                        workspace_root,
                        revert.staged_contents,
                        original_states=current_states,
                        target_modes=revert.target_modes,
                    )
                self.discard(workspace_root, directory.name)
                recovered += 1
        return recovered

    def _revert_from_manifest(
        self,
        workspace_root: Path,
        checkpoint_directory: Path,
        manifest: dict[str, Any],
    ) -> PatchRevert:
        expected_current = {}
        staged_contents = {}
        target_modes = {}
        for entry in manifest["entries"]:
            target = resolve_checkpoint_target(workspace_root, entry["path"])
            expected_current[target] = self._read_state(
                checkpoint_directory,
                entry["after"],
            )
            staged_contents[target] = self._read_state(
                checkpoint_directory,
                entry["before"],
            )
            target_modes[target] = int(entry["before"]["mode"])
        return PatchRevert(
            checkpoint_id=manifest["checkpoint_id"],
            expected_current=expected_current,
            staged_contents=staged_contents,
            target_modes=target_modes,
        )

    def _workspace_directory(self, workspace_root: Path) -> Path:
        identity = hashlib.sha256(str(workspace_root).encode("utf-8")).hexdigest()
        return self.state_root / identity

    def _checkpoint_directory(
        self,
        workspace_root: Path,
        checkpoint_id: str,
    ) -> Path:
        validate_checkpoint_id(checkpoint_id)
        return self._workspace_directory(workspace_root) / "checkpoints" / checkpoint_id

    def _load_manifest(
        self,
        workspace_root: Path,
        checkpoint_id: str,
    ) -> tuple[Path, dict[str, Any]]:
        checkpoint_directory = self._checkpoint_directory(
            workspace_root.resolve(),
            checkpoint_id,
        )
        reject_existing_symlink_chain(self.state_root)
        manifest_path = checkpoint_directory / "manifest.json"
        reject_symlink(checkpoint_directory)
        reject_symlink(manifest_path)
        if not manifest_path.is_file():
            raise ValueError("checkpoint does not exist")
        manifest = read_signed_manifest(
            manifest_path,
            self.state_root,
            checkpoint_id,
        )
        return checkpoint_directory, manifest

    def _write_manifest(
        self,
        checkpoint_directory: Path,
        manifest: dict[str, Any],
    ) -> None:
        write_signed_manifest(
            checkpoint_directory / "manifest.json",
            manifest,
            self.state_root,
        )

    def _write_state(
        self,
        checkpoint_directory: Path,
        blob_name: str,
        content: str | None,
        mode: int,
    ) -> dict[str, Any]:
        if content is None:
            return {"exists": False, "sha256": "", "mode": mode, "blob": ""}
        encoded = content.encode("utf-8")
        atomic_write_text(checkpoint_directory / blob_name, content)
        return {
            "exists": True,
            "sha256": hashlib.sha256(encoded).hexdigest(),
            "mode": mode,
            "blob": blob_name,
        }

    def _read_state(
        self,
        checkpoint_directory: Path,
        state: Any,
    ) -> str | None:
        if not isinstance(state, dict) or not isinstance(state.get("exists"), bool):
            raise ValueError("checkpoint manifest is invalid")
        if state["exists"] is False:
            return None
        blob_name = state.get("blob")
        expected_sha256 = state.get("sha256")
        if not isinstance(blob_name, str) or Path(blob_name).name != blob_name:
            raise ValueError("checkpoint manifest is invalid")
        blob_path = checkpoint_directory / blob_name
        reject_symlink(blob_path)
        if not blob_path.is_file():
            raise ValueError("checkpoint content is missing")
        content = blob_path.read_text(encoding="utf-8")
        actual_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if actual_sha256 != expected_sha256:
            raise ValueError("checkpoint content SHA-256 mismatch")
        return content


def commit_checkpointed_text_changes(
    store: PatchCheckpointStore,
    workspace_root: Path,
    staged_contents: dict[Path, str | None],
    *,
    target_modes: dict[Path, int] | None = None,
) -> str:
    original_states = capture_text_states(staged_contents)
    checkpoint_id = store.prepare(workspace_root, original_states, staged_contents)
    files_committed = False
    try:
        commit_text_changes(
            workspace_root,
            staged_contents,
            original_states=original_states,
            target_modes=target_modes,
        )
        files_committed = True
        store.mark_committed(workspace_root, checkpoint_id)
    except Exception as commit_error:
        rollback_error = None
        if files_committed:
            try:
                commit_text_changes(
                    workspace_root,
                    {target: state.content for target, state in original_states.items()},
                    target_modes={target: state.mode for target, state in original_states.items()},
                )
            except Exception as exc:
                rollback_error = exc
        try:
            store.discard(workspace_root, checkpoint_id)
        except Exception as discard_error:
            if rollback_error is None:
                rollback_error = discard_error
        if rollback_error is not None:
            raise RuntimeError(
                f"checkpoint commit failed: {commit_error}; rollback failed: {rollback_error}"
            ) from commit_error
        raise
    return checkpoint_id
