"""Probe 3: subagent() & Handoff parameter parity + Windows teardown check."""

from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sophiagraph.models import MemoryNamespace

from openminion import Agent, AgentOutputValidationError, Handoff, subagent, tool
from openminion.api.handoff import DelegatedMemoryReadRequest


class ChildModel(BaseModel):
    status: str


@tool(min_scope="READ_ONLY", idempotent=True)
def parent_only_tool(x: str) -> str:
    """Only attached to parent."""
    return f"parent:{x}"


@tool(min_scope="READ_ONLY", idempotent=True)
def child_only_tool(x: str) -> str:
    """Only attached to child."""
    return f"child:{x}"


def _init_two_agent_config(tmp_path: Path) -> Path:
    home_dir = tmp_path / "home"
    data_dir = home_dir / ".openminion"
    home_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = tmp_path / "agents.json"

    os.environ["OPENMINION_HOME"] = str(home_dir)
    os.environ["OPENMINION_DATA_ROOT"] = str(data_dir)

    subprocess.run(
        [sys.executable, "-m", "openminion", "--config", str(cfg_path), "config", "init", "--provider", "echo", "--force"],
        check=True,
        capture_output=True,
        text=True,
    )
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    data["default_agent"] = "openminion"
    data["agents"]["custom_agent"] = {
        "default_channel": "console",
        "name": "custom_agent",
        "provider": "echo",
        "role": "custom echo profile",
        "system_prompt": "",
        "thinking": "",
    }
    cfg_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return cfg_path


def main() -> int:
    print("=== 1. Signature diff: Agent.__init__ vs subagent ===")
    agent_params = set(inspect.signature(Agent.__init__).parameters) - {"self"}
    sub_params = set(inspect.signature(subagent).parameters) - {"parent"}
    print("In Agent.__init__ ONLY:", sorted(agent_params - sub_params))
    print("In subagent() ONLY:", sorted(sub_params - agent_params))
    print("Shared:", sorted(agent_params & sub_params))

    print("\n=== 2. Runtime parity & Windows teardown checks ===")
    td = tempfile.TemporaryDirectory(prefix="om_subagent_probe_")
    tmp_path = Path(td.name)
    cfg_path = _init_two_agent_config(tmp_path)

    with Agent(
        config_path=str(cfg_path),
        agent_id="custom_agent",
        name="parent_custom",
        tools=[parent_only_tool],
        session_id="parent-sess",
    ) as parent:
        # Case A: Does subagent(parent) inherit parent's agent_id or session_id?
        child_a = subagent(parent, name="child_a", instructions="Reply briefly.", tools=[child_only_tool])
        print(
            f"[Case A: parent agent_id propagation] parent.agent_id={parent.agent_id!r}, "
            f"child_a.agent_id={child_a.agent_id!r}, child_a.session_id={child_a.session_id!r}, "
            f"child_a.tools={child_a.tools!r}"
        )
        res_a = child_a.run("hello from child_a")
        print(f"  child_a.run ok -> text={res_a.text!r}, raw.agent_id={res_a.raw.get('agent_id')!r}")

        # Case B: What if default_agent is removed from agents.json while parent specifies agent_id="custom_agent"?
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        data["agents"].pop("openminion", None)
        data.pop("default_agent", None)
        cfg_path_no_default = tmp_path / "agents_no_default.json"
        cfg_path_no_default.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            with Agent(config_path=str(cfg_path_no_default), agent_id="custom_agent", name="p2") as p2:
                c2 = subagent(p2, name="c2", instructions="hi")
                r2 = c2.run("hello")
                print(f"[Case B: missing default_agent] PASSED: {r2.text!r}")
        except Exception as exc:
            print(f"[Case B: missing default_agent] FAILED {type(exc).__name__}: {exc}")

        # Case B2: multi-agent config WITHOUT default_agent when parent explicitly passes agent_id
        data_multi_no_def = json.loads(cfg_path.read_text(encoding="utf-8"))
        data_multi_no_def.pop("default_agent", None)
        cfg_multi_no_def = tmp_path / "agents_multi_no_default.json"
        cfg_multi_no_def.write_text(json.dumps(data_multi_no_def, indent=2), encoding="utf-8")
        try:
            with Agent(config_path=str(cfg_multi_no_def), agent_id="custom_agent", name="p_multi") as p_multi:
                r_m = p_multi.run("hello")
                print(f"[Case B2: multi-agent no default_agent + explicit agent_id] PASSED: {r_m.text!r}")
        except Exception as exc:
            print(f"[Case B2: multi-agent no default_agent + explicit agent_id] FAILED {type(exc).__name__}: {exc}")

        # Case C: output_type on subagent under echo
        child_c = subagent(parent, name="child_c", output_type=ChildModel)
        try:
            child_c.run("hello")
            print("[Case C: output_type] unexpected pass under echo")
        except AgentOutputValidationError as exc:
            print(f"[Case C: output_type] AgentOutputValidationError raised cleanly: {exc.raw_text!r}")

        # Case D: approval_callback on subagent.run
        called: list[str] = []
        child_d = subagent(parent, name="child_d")
        res_d = child_d.run("hello", approval_callback=lambda t, a, i: called.append(t) or True)
        print(f"[Case D: approval_callback] ok text={res_d.text!r} callbacks={called}")

        # Case E: Delegated memory + nested subagent
        mem_req = DelegatedMemoryReadRequest(
            namespaces=(MemoryNamespace(agent_id="parent_custom"),),
            record_types=("fact",),
        )
        child_e = subagent(parent, name="child_e", memory=mem_req)
        try:
            res_e = child_e.run("hello with memory")
            print(f"[Case E1: delegated memory run] ok text={res_e.text!r}")
        except Exception as exc:
            print(f"[Case E1: delegated memory run] FAILED {type(exc).__name__}: {exc}")

        grandchild = subagent(child_e, name="grandchild")
        try:
            res_g = grandchild.run("hello grandchild")
            print(f"[Case E2: nested subagent without memory] ok text={res_g.text!r}")
        except Exception as exc:
            print(f"[Case E2: nested subagent without memory] FAILED {type(exc).__name__}: {exc}")

        # Case F: Handoff inspection
        peer = Agent(config_path=str(cfg_path), agent_id="custom_agent", name="peer")
        h = Handoff(target=peer)
        print(f"[Case F: Handoff] resolved_name={h.resolved_name()!r} resolved_desc={h.resolved_description()!r}")
        peer.close()

        # Check parent runtime registry for leaked child tools
        reg_names = sorted(str(t) for t in parent._ensure_runtime().tools.list())
        leaked = [n for n in reg_names if "child_only_tool" in n]
        print(f"[Case G: tool leak check] child_only_tool in registry after run: {leaked}")

    print("\n=== 3. Windows TemporaryDirectory cleanup right after Agent.__exit__ ===")
    try:
        td.cleanup()
        print("TemporaryDirectory.cleanup(): OK (no locked SQLite handles)")
    except Exception as exc:
        print(f"TemporaryDirectory.cleanup(): FAILED {type(exc).__name__}: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
