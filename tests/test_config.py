"""engines.yaml policy: Claude is the main engine; roles use only Claude Haiku or Sonnet."""

from kernel import config
from kernel.tasks import list_tasks, load_task


def test_roles_use_only_claude_haiku_or_sonnet():
    cfg = config.load_engines()
    assert cfg["default_engine"] == "claude"
    for name in cfg["roles"]:
        rc = config.role_config(name)
        assert rc.engine == "claude", name
        assert rc.model in ("haiku", "sonnet"), (name, rc.model)
        assert (config.ROLES / f"{name}.md").exists(), name


def test_unit_roles_are_sonnet_worker_and_haiku_management():
    assert config.role_config("worker").model == "sonnet"
    assert config.role_config("charter").model == "haiku" and config.role_config("reviewer").model == "haiku"
    # only the latest stage's roles exist: the Stage 0 single-agent "quick" role is gone
    assert set(config.load_engines()["roles"]) == {"charter", "worker", "reviewer", "planner", "task_worker",
                                                   "decider", "activity_modeller", "driver_labeller",
                                                   "contract_writer", "parent", "s4", "diagnosis", "chooser"}


def test_stage3_roles_sonnet_for_judgement_haiku_for_labels():
    for r in ("activity_modeller", "contract_writer", "parent"):
        assert config.role_config(r).model == "sonnet"
        assert set(config.role_config(r).tools) <= {"Read", "Glob", "Grep"}
    assert config.role_config("driver_labeller").model == "haiku"


def test_health_diagnosis_resolves_its_own_read_only_role():
    rc = config.role_config("diagnosis")
    assert (rc.role, rc.engine, rc.model, rc.tools) == ("diagnosis", "claude", "sonnet", ["Read"])
    assert config.role_prompt(rc.role)


def test_stage2_roles():
    assert config.role_config("planner").model == "sonnet" and config.role_config("task_worker").model == "sonnet"
    assert set(config.role_config("planner").tools) <= {"Read", "Glob", "Grep"}
    # a task worker has no bare Edit/Write: the kernel adds Edit rules for its owned files only
    assert not {"Edit", "Write"} & set(config.role_config("task_worker").tools)
    assert config.load_engines()["scheduler"]["concurrency"] == 3


def test_codex_stays_configured_but_unused_by_default():
    cfg = config.load_engines()
    assert "codex" in cfg["engines"]
    assert config.role_config("worker", engine="codex").engine == "codex"  # still selectable per run


def test_charter_and_reviewer_are_cheap_and_read_only():
    for role in ("charter", "reviewer"):
        rc = config.role_config(role)
        assert rc.engine == "claude" and rc.model in ("haiku", "sonnet")
        assert set(rc.tools) <= {"Read", "Glob", "Grep"}, role  # they never change files


def test_worker_bash_is_narrow():
    tools = config.role_config("worker").tools
    bash = [t for t in tools if t.startswith("Bash")]
    assert "Bash(python *)" not in bash and "Bash(git *)" not in bash  # step 0: no blanket rules
    assert all(t.startswith(("Bash(python -m pytest", "Bash(pytest", "Bash(git ", "Bash(cd ", "Bash(node ")) for t in bash), bash
