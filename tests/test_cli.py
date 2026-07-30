import importlib
import json
import os
import subprocess
from argparse import Namespace
from pathlib import Path

from kagent import __version__


def test_cli_entrypoint_is_delegated_to_cli_main_module():
    from kagent import cli

    cli_main = importlib.import_module("kagent.cli.main")

    assert cli.main is cli_main.main


def test_cli_defaults_goal_runs_to_runtime_mode():
    from kagent.cli.main import _apply_default_cli_mode

    args = Namespace(
        deterministic=False,
        runtime=False,
        runtime_plan="",
        goal="write an internal rollout plan",
        list_tools=False,
        list_faults=False,
        graph=False,
        version=False,
        plan=False,
        summary=False,
        max_steps=None,
        max_retries=None,
        inject_wrong_answer=[],
        inject_fault=[],
    )

    _apply_default_cli_mode(args)

    assert args.runtime is True
    assert args.deterministic is False


def test_cli_rejects_removed_classic_flag_without_traceback():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "--classic",
        ],
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 2
    assert completed.stdout == ""
    assert "unrecognized arguments: --classic" in completed.stderr
    assert "Traceback" not in completed.stderr


def test_cli_requires_goal_without_interactive_fallback():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
        ],
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 2
    assert completed.stdout == ""
    assert (
        "goal is required unless --list-tools, --graph, --version, or --configure is used"
        in completed.stderr
    )
    assert "Traceback" not in completed.stderr


def test_cli_help_excludes_removed_interactive_flags():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "--help",
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    assert completed.stderr == ""
    assert "--interactive" not in completed.stdout
    assert "--interactive-json" not in completed.stdout
    assert "--session-memory" not in completed.stdout
    assert "--classic" not in completed.stdout


def test_cli_lists_registered_tools():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "--list-tools",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(completed.stdout)

    assert completed.stderr == ""
    assert "apply_patch" in payload["tools"]
    assert "artifact" in payload["tools"]
    assert "note" in payload["tools"]
    assert "calculate_sum" not in payload["tools"]


def test_cli_lists_verbose_tool_metadata():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "--list-tools",
            "--verbose",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(completed.stdout)

    assert completed.stderr == ""
    first_tool = payload["tools"][0]
    assert first_tool["name"] == "apply_patch"
    assert first_tool["approval_required_by_default"] == "false"
    assert "input_schema" in first_tool
    assert "output_schema" in first_tool


def test_cli_lists_runtime_tool_metadata_when_runtime_mode_is_enabled():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "--runtime",
            "--list-tools",
            "--verbose",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(completed.stdout)
    by_name = {item["name"]: item for item in payload["tools"]}

    assert completed.stderr == ""
    assert "read_file" in by_name
    assert "list_files" in by_name
    assert by_name["apply_patch"]["approval_required_by_default"] == "false"
    assert by_name["apply_patch"]["input_schema"]["required"] == ["patch"]
    assert by_name["apply_patch"]["output_schema"]["required"] == [
        "changed_files",
        "file_count",
    ]
    assert by_name["artifact"]["approval_required_by_default"] == "false"
    assert by_name["artifact"]["output_schema"]["required"] == [
        "artifact_id",
        "title",
        "kind",
        "format",
        "content",
        "tags",
        "bytes",
    ]
    assert by_name["http_request"]["approval_required_by_default"] == "true"
    assert by_name["http_request"]["input_schema"]["required"] == ["url"]
    assert by_name["http_request"]["output_schema"]["required"] == [
        "url",
        "status_code",
        "content_type",
        "body_text",
        "bytes",
        "truncated",
    ]
    assert by_name["list_files"]["approval_required_by_default"] == "false"
    assert by_name["list_files"]["output_schema"]["required"] == [
        "root",
        "entries",
        "file_count",
        "truncated",
    ]
    assert by_name["open_app"]["approval_required_by_default"] == "true"
    assert by_name["open_app"]["input_schema"]["required"] == ["application"]
    assert by_name["open_app"]["output_schema"]["required"] == [
        "application",
        "opened",
        "command",
    ]
    assert by_name["open_url"]["approval_required_by_default"] == "true"
    assert by_name["open_url"]["input_schema"]["required"] == ["url"]
    assert by_name["open_url"]["output_schema"]["required"] == [
        "url",
        "opened",
        "application",
        "command",
    ]
    assert by_name["read_file"]["approval_required_by_default"] == "false"
    assert by_name["read_file"]["input_schema"]["required"] == ["path"]
    assert by_name["read_file"]["output_schema"]["required"] == [
        "path",
        "content",
        "bytes",
        "truncated",
        "sha256",
    ]
    assert by_name["rubric_score"]["input_schema"]["required"] == ["criteria"]
    assert by_name["rubric_score"]["output_schema"]["required"] == [
        "criteria",
        "passed",
        "failed",
        "total",
        "score_percent",
        "blocking_failures",
        "failed_criteria",
    ]


def test_cli_can_print_graph_topology_without_goal():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "--graph",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(completed.stdout)

    assert completed.stderr == ""
    assert payload["runtime_engine"] == "langgraph"
    assert payload["entry_point"] == "prepare"
    assert "runtime_loop" in payload["nodes"]
    assert "runtime_loop -> finalize" in payload["edges"]


def test_cli_can_print_runtime_graph_topology_without_goal():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "--runtime",
            "--graph",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(completed.stdout)

    assert completed.stderr == ""
    assert payload == {
        "runtime_engine": "langgraph",
        "entry_point": "prepare",
        "terminal": "END",
        "nodes": [
            "prepare",
            "planner",
            "prepare_action",
            "mark_action_executing",
            "execute_action",
            "runtime_loop",
            "finalize",
        ],
        "edges": [
            "prepare -> planner",
            "planner -> prepare_action | runtime_loop",
            "prepare_action -> mark_action_executing | runtime_loop",
            "mark_action_executing -> execute_action | runtime_loop",
            "execute_action -> runtime_loop",
            "runtime_loop -> finalize",
            "finalize -> END",
        ],
        "loop": (
            "planner checkpoints the first plan; directly allowed single actions "
            "use action checkpoints; runtime_loop handles remaining execution and "
            "replanning"
        ),
        "runtime_loop_nodes": [
            "planner",
            "plan_parser",
            "policy",
            "executor",
            "observation",
            "replan_or_finish",
        ],
        "execution_flow": [
            "cli_goal_input",
            "provider_and_memory_context",
            "langgraph_prepare",
            "langgraph_planner",
            "langgraph_prepare_action",
            "policy",
            "langgraph_mark_action_executing",
            "langgraph_execute_action",
            "executor",
            "observation",
            "replan_or_finish",
            "langgraph_finalize",
            "cli_render",
        ],
    }


def test_cli_can_print_package_version_without_goal():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "--version",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(completed.stdout)

    assert completed.stderr == ""
    assert payload == {"version": __version__}


def test_cli_output_file_also_applies_to_introspection_commands(tmp_path):
    output_path = tmp_path / "version.json"
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "--version",
            "--output",
            str(output_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    assert completed.stderr == ""
    assert json.loads(output_path.read_text()) == json.loads(completed.stdout)


def test_cli_can_run_codex_style_runtime_with_inline_plan():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "score readiness",
            "--runtime",
            "--runtime-plan",
            (
                '{"actions":[{"id":"step-1","tool":"rubric_score",'
                '"input":{"criteria":[{"name":"Runnable","passed":true}]},'
                '"reason":"score"}],"final_answer":"ready"}'
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(completed.stdout)

    assert completed.stderr == ""
    assert payload["trace_type"] == "codex_runtime"
    assert payload["status"] == "done"
    assert payload["answer"].startswith(
        "Problem: score readiness\nAction: rubric_score\nResult: "
    )
    assert '"score_percent": 100.0' in payload["answer"]
    assert payload["observations"][0]["output"]["score_percent"] == 100.0


def test_cli_missing_runtime_provider_config_for_goal_avoids_argparse_usage(tmp_path):
    env = os.environ.copy()
    env.pop("KAGENT_LLM_BASE_URL", None)
    env.pop("KAGENT_LLM_MODEL", None)
    env.pop("KAGENT_LLM_API_KEY", None)
    env["KAGENT_LLM_CONFIG_PATH"] = str(tmp_path / "missing-provider.json")

    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "draft an internal rollout checklist",
        ],
        capture_output=True,
        text=True,
        env=env,
    )

    assert completed.returncode == 2
    assert completed.stdout == ""
    assert "kagent runtime provider is not configured." in completed.stderr
    assert "usage:" not in completed.stderr
    assert "Traceback" not in completed.stderr


def test_cli_provider_setup_collects_values_and_saves_config(tmp_path):
    from kagent.cli.main import _configure_runtime_provider_interactively
    from kagent.providers.llm import LLMProviderConfig, ProviderKind

    prompts = []
    answers = iter(["1", "https://provider.example/v1", "provider-model"])
    saved_configs = []

    def input_answer(prompt):
        prompts.append(prompt)
        return next(answers)

    def save_config(config):
        saved_configs.append(config)
        return str(tmp_path / "provider.json")

    config = _configure_runtime_provider_interactively(
        LLMProviderConfig,
        default_config_path=lambda: str(tmp_path / "provider.json"),
        save_config=save_config,
        input_fn=input_answer,
        secret_input_fn=lambda _prompt: "secret-key",
    )

    assert prompts[0].startswith("Provider")
    assert config.provider == ProviderKind.OPENAI_COMPATIBLE
    assert config.base_url == "https://provider.example/v1"
    assert config.model == "provider-model"
    assert config.api_key == "secret-key"
    assert saved_configs == [config]


def test_cli_provider_setup_allows_custom_openai_compatible_values(tmp_path):
    from kagent.cli.main import _configure_runtime_provider_interactively
    from kagent.providers.llm import LLMProviderConfig, ProviderKind

    answers = iter(["1", "https://gateway.example/v1", "gateway-model"])
    saved_configs = []

    def save_config(config):
        saved_configs.append(config)
        return str(tmp_path / "provider.json")

    config = _configure_runtime_provider_interactively(
        LLMProviderConfig,
        default_config_path=lambda: str(tmp_path / "provider.json"),
        save_config=save_config,
        input_fn=lambda _prompt: next(answers),
        secret_input_fn=lambda _prompt: "secret-key",
    )

    assert config.provider == ProviderKind.OPENAI_COMPATIBLE
    assert config.base_url == "https://gateway.example/v1"
    assert config.model == "gateway-model"
    assert config.api_key == "secret-key"
    assert saved_configs == [config]


def test_cli_configure_flag_rejects_goal_without_traceback():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "--configure",
            "draft plan",
        ],
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 2
    assert "--configure cannot be combined with a goal" in completed.stderr
    assert "Traceback" not in completed.stderr


def test_cli_runtime_accepts_non_secret_metadata_and_tags():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "score readiness",
            "--runtime",
            "--runtime-plan",
            (
                '{"actions":[{"id":"step-1","tool":"note",'
                '"input":{"text":"ready"},"reason":"capture"}],'
                '"final_answer":"ready"}'
            ),
            "--tag",
            "release",
            "--tag",
            "ops",
            "--tag",
            "release",
            "--metadata",
            "workflow=launch",
            "--metadata",
            "ticket=REL-123",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(completed.stdout)

    assert completed.stderr == ""
    assert payload["metadata"] == {"ticket": "REL-123", "workflow": "launch"}
    assert payload["tags"] == ["ops", "release"]


def test_cli_runtime_can_persist_trace_to_trace_dir(tmp_path):
    trace_dir = tmp_path / "runtime-traces"
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "score readiness",
            "--runtime",
            "--runtime-plan",
            '{"actions":[],"final_answer":"ready"}',
            "--trace-dir",
            str(trace_dir),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    payload = json.loads(completed.stdout)
    trace_path = Path(payload["trace_path"])
    trace_payload = json.loads(trace_path.read_text())

    assert completed.stderr == ""
    assert trace_path.parent == trace_dir
    assert trace_path.name == f"{payload['run_id']}.json"
    assert trace_payload == payload


def test_cli_runtime_trace_persistence_writes_once():
    from kagent.cli.main import _persist_runtime_cli_trace

    calls = []
    payload = {"run_id": "run-123", "status": "done"}

    def persist_trace(trace, trace_dir):
        calls.append({"trace": dict(trace), "trace_dir": trace_dir})
        return "/tmp/traces/run-123.json"

    _persist_runtime_cli_trace(payload, "/tmp/traces", persist_trace)

    assert payload["trace_path"] == "/tmp/traces/run-123.json"
    assert calls == [
        {
            "trace": {
                "run_id": "run-123",
                "status": "done",
                "trace_path": "/tmp/traces/run-123.json",
            },
            "trace_dir": "/tmp/traces",
        }
    ]


def test_cli_runtime_rejects_secret_like_metadata_without_traceback():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "score readiness",
            "--runtime",
            "--runtime-plan",
            '{"actions":[],"final_answer":"ready"}',
            "--metadata",
            "api_key=secret",
        ],
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 2
    assert "metadata" in completed.stderr
    assert "Traceback" not in completed.stderr


def test_cli_runtime_rejects_secret_like_metadata_values_without_traceback():
    api_key = "sk-" + "metadata-redaction-value"

    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "score readiness",
            "--runtime",
            "--runtime-plan",
            '{"actions":[],"final_answer":"ready"}',
            "--metadata",
            f"ticket={api_key}",
        ],
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 2
    assert "metadata values must not contain secret-like values" in completed.stderr
    assert api_key not in completed.stderr
    assert "Traceback" not in completed.stderr


def test_cli_runtime_setup_message_keeps_brand_presence():
    from kagent.cli.provider import runtime_setup_message

    message = runtime_setup_message(
        config_path="/Users/kaka/.config/kagent/provider.json",
        color=False,
    )

    assert message.splitlines()[0] == "kagent setup"
    assert "[K]" not in message
    assert "Configure your provider once." in message
    assert "K-bot" not in message
    assert "(o_o)" not in message
    assert "/Users/kaka/.config/kagent/provider.json" in message


def test_cli_defaults_history_to_kagent_home_after_migration(monkeypatch, tmp_path):
    from kagent.cli.memory import default_runtime_history_path
    from kagent.utils import paths as path_utils

    calls = []
    monkeypatch.setattr(
        path_utils,
        "migrate_legacy_kagent_state",
        lambda env: calls.append(env),
        raising=False,
    )
    env = {"HOME": str(tmp_path)}

    assert default_runtime_history_path(env) == str(
        tmp_path / ".kagent" / "state" / "history"
    )
    assert calls == [env]


def test_cli_history_can_be_disabled_by_env(monkeypatch):
    from kagent.cli.memory import default_runtime_history_path
    from kagent.utils import paths as path_utils

    monkeypatch.setattr(
        path_utils,
        "migrate_legacy_kagent_state",
        lambda env: (_ for _ in ()).throw(AssertionError("migration called")),
        raising=False,
    )

    assert default_runtime_history_path({"KAGENT_HISTORY_PATH": ""}) == ""


def test_cli_can_clear_runtime_history_file(tmp_path):
    from kagent.cli.memory import clear_runtime_history

    history_path = tmp_path / "state" / "kagent" / "history"
    history_path.parent.mkdir(parents=True)
    history_path.write_text("old prompt\n", encoding="utf-8")
    history_path.chmod(0o600)

    clear_runtime_history(str(history_path))

    assert history_path.read_text(encoding="utf-8") == ""
    assert history_path.parent.stat().st_mode & 0o777 == 0o700
    assert history_path.stat().st_mode & 0o777 == 0o600


def test_cli_session_memory_rejects_group_or_world_readable_file(tmp_path):
    from kagent.cli.memory import load_runtime_session_memory

    memory_path = tmp_path / "agent-memory.json"
    memory_path.write_text(
        json.dumps({"schema_version": "1", "turns": [{"user": "kaka"}]}),
        encoding="utf-8",
    )
    memory_path.chmod(0o644)

    try:
        load_runtime_session_memory(str(memory_path), max_turns=12)
    except ValueError as exc:
        assert "session memory file must be owner-only" in str(exc)
    else:
        raise AssertionError("unsafe session memory file was loaded")


def test_cli_session_memory_can_use_shared_system_tmp_without_changing_its_mode():
    from uuid import uuid4

    from kagent.cli.memory import load_runtime_session_memory, save_runtime_session_memory

    system_tmp = Path("/tmp")
    if not system_tmp.exists() or not os.access(system_tmp, os.W_OK):
        return
    before_mode = system_tmp.stat().st_mode & 0o7777
    memory_path = system_tmp / f"kagent-memory-{uuid4().hex}.json"
    try:
        save_runtime_session_memory(
            str(memory_path),
            [{"user": "kaka", "assistant": "ready"}],
        )

        memory = load_runtime_session_memory(str(memory_path), max_turns=12)

        assert memory.turns == [{"user": "kaka", "assistant": "ready"}]
        assert memory_path.stat().st_mode & 0o777 == 0o600
        assert system_tmp.stat().st_mode & 0o7777 == before_mode
    finally:
        memory_path.unlink(missing_ok=True)


def test_cli_session_memory_rejects_symlink_file(tmp_path):
    from kagent.cli.memory import load_runtime_session_memory

    target_path = tmp_path / "target-memory.json"
    target_path.write_text(
        json.dumps({"schema_version": "1", "turns": [{"user": "kaka"}]}),
        encoding="utf-8",
    )
    target_path.chmod(0o600)
    memory_path = tmp_path / "agent-memory.json"
    memory_path.symlink_to(target_path)

    try:
        load_runtime_session_memory(str(memory_path), max_turns=12)
    except ValueError as exc:
        assert "session memory file must not be a symlink" in str(exc)
    else:
        raise AssertionError("symlink session memory file was loaded")


def test_cli_session_memory_rejects_symlink_file_on_save(tmp_path):
    from kagent.cli.memory import save_runtime_session_memory

    target_path = tmp_path / "target-memory.json"
    target_path.write_text(
        json.dumps({"schema_version": "1", "turns": []}),
        encoding="utf-8",
    )
    target_path.chmod(0o600)
    memory_path = tmp_path / "agent-memory.json"
    memory_path.symlink_to(target_path)

    try:
        save_runtime_session_memory(
            str(memory_path),
            [{"user": "kaka", "assistant": "ready"}],
        )
    except ValueError as exc:
        assert "session memory file must not be a symlink" in str(exc)
    else:
        raise AssertionError("session memory was saved through a symlink file")


def test_cli_session_memory_rejects_symlink_parent_on_load(tmp_path):
    from kagent.cli.memory import load_runtime_session_memory

    target_dir = tmp_path / "target-memory-dir"
    target_dir.mkdir()
    target_dir.chmod(0o700)
    memory_path = target_dir / "agent-memory.json"
    memory_path.write_text(
        json.dumps({"schema_version": "1", "turns": [{"user": "kaka"}]}),
        encoding="utf-8",
    )
    memory_path.chmod(0o600)
    linked_dir = tmp_path / "linked-memory-dir"
    linked_dir.symlink_to(target_dir)

    try:
        load_runtime_session_memory(str(linked_dir / "agent-memory.json"), max_turns=12)
    except ValueError as exc:
        assert "session memory path must not contain symlinks" in str(exc)
    else:
        raise AssertionError("session memory through symlink parent was loaded")


def test_cli_session_memory_rejects_nested_symlink_parent_on_load(tmp_path):
    from kagent.cli.memory import load_runtime_session_memory

    target_dir = tmp_path / "target-memory-dir"
    nested_dir = target_dir / "nested"
    nested_dir.mkdir(parents=True)
    target_dir.chmod(0o700)
    nested_dir.chmod(0o700)
    memory_path = nested_dir / "agent-memory.json"
    memory_path.write_text(
        json.dumps({"schema_version": "1", "turns": [{"user": "kaka"}]}),
        encoding="utf-8",
    )
    memory_path.chmod(0o600)
    linked_dir = tmp_path / "linked-memory-dir"
    linked_dir.symlink_to(target_dir)

    try:
        load_runtime_session_memory(
            str(linked_dir / "nested" / "agent-memory.json"),
            max_turns=12,
        )
    except ValueError as exc:
        assert "session memory path must not contain symlinks" in str(exc)
    else:
        raise AssertionError("session memory through nested symlink parent was loaded")


def test_cli_session_memory_rejects_symlink_parent_on_save(tmp_path):
    from kagent.cli.memory import save_runtime_session_memory

    target_dir = tmp_path / "target-memory-dir"
    target_dir.mkdir()
    target_dir.chmod(0o700)
    linked_dir = tmp_path / "linked-memory-dir"
    linked_dir.symlink_to(target_dir)

    try:
        save_runtime_session_memory(
            str(linked_dir / "agent-memory.json"),
            [{"user": "kaka", "assistant": "ready"}],
        )
    except ValueError as exc:
        assert "session memory path must not contain symlinks" in str(exc)
    else:
        raise AssertionError("session memory was saved through a symlink parent")


def test_cli_session_memory_rejects_nested_symlink_parent_on_save(tmp_path):
    from kagent.cli.memory import save_runtime_session_memory

    target_dir = tmp_path / "target-memory-dir"
    (target_dir / "nested").mkdir(parents=True)
    target_dir.chmod(0o700)
    (target_dir / "nested").chmod(0o700)
    linked_dir = tmp_path / "linked-memory-dir"
    linked_dir.symlink_to(target_dir)

    try:
        save_runtime_session_memory(
            str(linked_dir / "nested" / "agent-memory.json"),
            [{"user": "kaka", "assistant": "ready"}],
        )
    except ValueError as exc:
        assert "session memory path must not contain symlinks" in str(exc)
    else:
        raise AssertionError("session memory was saved through a nested symlink parent")


def test_cli_session_memory_redacts_secret_like_text_before_persisting(tmp_path):
    from kagent.cli.memory import save_runtime_session_memory

    memory_path = tmp_path / "agent-memory.json"
    api_key = "sk-" + "test-redaction-value"

    save_runtime_session_memory(
        str(memory_path),
        [
            {
                "user": (
                    f"use key {api_key} and "
                    "https://user:pass@example.com/v1"
                ),
                "assistant": "Authorization: Bearer super-secret-token",
            }
        ],
    )

    saved_text = memory_path.read_text(encoding="utf-8")
    saved_memory = json.loads(saved_text)

    assert api_key not in saved_text
    assert "super-secret-token" not in saved_text
    assert "user:pass@example.com" not in saved_text
    assert "[REDACTED_API_KEY]" in saved_memory["turns"][0]["user"]
    assert "https://[REDACTED_CREDENTIALS]@example.com/v1" in saved_memory["turns"][0]["user"]
    assert "Authorization: Bearer [REDACTED_TOKEN]" in saved_memory["turns"][0]["assistant"]


def test_cli_session_memory_tightens_existing_parent_directory(tmp_path):
    from kagent.cli.memory import save_runtime_session_memory

    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    memory_dir.chmod(0o755)
    memory_path = memory_dir / "agent-memory.json"

    save_runtime_session_memory(
        str(memory_path),
        [{"user": "kaka", "assistant": "ready"}],
    )

    assert memory_dir.stat().st_mode & 0o777 == 0o700
    assert memory_path.stat().st_mode & 0o777 == 0o600


def test_cli_session_memory_tightens_existing_parent_directory_on_load(tmp_path):
    from kagent.cli.memory import load_runtime_session_memory

    memory_dir = tmp_path / "memory"
    memory_dir.mkdir()
    memory_dir.chmod(0o755)
    memory_path = memory_dir / "agent-memory.json"
    memory_path.write_text(
        json.dumps(
            {"schema_version": "1", "turns": [{"user": "kaka", "assistant": "ready"}]}
        ),
        encoding="utf-8",
    )
    memory_path.chmod(0o600)

    memory = load_runtime_session_memory(str(memory_path), max_turns=12)

    assert memory == [{"user": "kaka", "assistant": "ready"}]
    assert memory_dir.stat().st_mode & 0o777 == 0o700


def test_cli_can_save_runtime_trace_snapshot_owner_only(tmp_path):
    from kagent.cli.trace import save_runtime_trace_snapshot_or_raise

    trace_path = tmp_path / "nested" / "last trace.json"

    saved_path = save_runtime_trace_snapshot_or_raise(
        {"run_id": "run-123", "status": "done"},
        str(trace_path),
    )

    payload = json.loads(trace_path.read_text(encoding="utf-8"))
    assert saved_path == str(trace_path)
    assert payload == {"run_id": "run-123", "status": "done"}
    assert trace_path.stat().st_mode & 0o777 == 0o600


def test_cli_reports_invalid_retry_config_without_traceback():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "calculate 2 + 3",
            "--max-retries",
            "-1",
        ],
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 2
    assert "--max-retries is no longer supported" in completed.stderr
    assert "Traceback" not in completed.stderr


def test_cli_reports_invalid_step_config_without_traceback():
    completed = subprocess.run(
        [
            ".venv/bin/python",
            "-m",
            "kagent.cli",
            "calculate 2 + 3",
            "--max-steps",
            "0",
        ],
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 2
    assert "--max-steps is no longer supported; use --max-iterations" in completed.stderr
    assert "Traceback" not in completed.stderr
