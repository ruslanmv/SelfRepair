"""Synthetic maintenance only. Never construct a production client."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from selfrepair.agent_repair import workspace
from selfrepair.agent_repair.maintenance import Case, Grant, Ports, RepairGate, digest

BASE = "abcd" * 10
PATCH = """diff --git a/hello.py b/hello.py
--- a/hello.py
+++ b/hello.py
@@ -1 +1 @@
-greeting = "wrong"
+greeting = "Hello, stdio World!"
"""


def ref(*parts):
    return digest(json.dumps(parts, separators=(",", ":")))


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setenv("SELFREPAIR_ENV", "test")
    case = Case(
        digest("incident"), "example/hello", BASE, ("hello.py",), "wrong_greeting",
        "isolated-stdio-oracle", digest("fixture"), ref("case", "fix"), (ref("fix", "output"),),
        ((ref("case", "control"), (ref("control", "output"),)),),
    )
    before, after = ref("run", "original"), ref("run", "candidate")
    verdict = {
        "schema": "langreplay.repair-verdict/v1", "evaluated": True, "status": "pass",
        "os_verdict": "pass", "original": "fail", "baseline": "fail", "reproduced": True,
        "candidate": "pass", "baseline_id": before, "candidate_id": after, "base_commit": BASE,
        "patch_ref": digest(PATCH), "fixture_revision": case.fixture_revision,
        "case_id": case.case_id, "criterion_ids": list(case.criteria),
        "guards": [{"case_id": case.guards[0][0], "criterion_ids": list(case.guards[0][1]),
                    "original": "pass", "baseline": "pass", "candidate": "pass",
                    "reproduced": True, "unchanged": True}],
    }
    preview = Mock(return_value=SimpleNamespace(
        status="ok", stubbed=False, changed_files=["hello.py"], patch_preview=PATCH,
        raw={"demo": False, "base_commit": BASE},
    ))

    def observe(current, patch):
        return {
            "binding": current.binding, "patch_ref": digest(patch) if patch else None,
            "environment": "isolated-hello", "isolated": True, "demo": False, "calls": 1,
            "verifier": current.verifier, "run_ref": after if patch else before,
            "result": "exact_greeting" if patch else "wrong_greeting",
        }

    ports = Ports(
        grant=Mock(return_value=Grant(case.binding, 1)), stopped=Mock(return_value=False),
        observe=Mock(side_effect=observe), health=Mock(return_value={"coder_demo": False}),
        plan=Mock(return_value={"steps": [{"files": [{"path": "hello.py", "action": "MODIFY"}]}]}),
        preview=preview, replay=Mock(return_value=verdict),
    )
    return SimpleNamespace(case=case, ports=ports, db=tmp_path / "intake.db", verdict=verdict)


def test_one_preview_under_race_and_restart_then_revoke(rig):
    gate = RepairGate(rig.db, rig.ports)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(gate.review, [rig.case] * 8))
    first = gate.review(rig.case)
    assert first.state == "eligible" and first.patch_ref == digest(PATCH)
    assert RepairGate(rig.db, rig.ports).review(rig.case) == first
    rig.ports.preview.assert_called_once()
    request = rig.ports.preview.call_args.args[0]
    assert request["sandbox"]["required"] and request["mode"] == "dry_run"
    assert request["base_commit"] == BASE and request["allowed_paths"] == ["hello.py"]
    assert request["human_approval"] and not request["auto_merge"]
    with pytest.raises(ValueError):
        gate.review(replace(rig.case, scope=("other.py",)))
    gate.pause()
    assert gate.review(rig.case).state == "revoked"
    assert gate.review(replace(rig.case, incident=digest("new"))).state == "paused"
    assert PATCH.encode() not in rig.db.read_bytes()


def test_never_run_in_default_environment(rig, monkeypatch):
    monkeypatch.delenv("SELFREPAIR_ENV")
    with pytest.raises(ValueError):
        RepairGate(rig.db, rig.ports)
    assert not rig.db.exists()


def test_timeout_never_previews(rig):
    gate = RepairGate(rig.db, rig.ports)
    assert gate.review(replace(rig.case, failure="timeout")).state == "transient"
    rig.ports.observe.assert_not_called()
    rig.ports.observe.side_effect = TimeoutError("do not store")
    assert gate.review(rig.case).state == "blocked"
    rig.ports.preview.assert_not_called()
    assert b"do not store" not in rig.db.read_bytes()


@pytest.mark.parametrize("reason", ["demo", "missing", "no_failure", "unisolated", "exhausted", "scope"])
def test_no_proposal_without_independent_baseline(rig, reason):
    p = rig.ports
    if reason == "demo":
        p.health.return_value["coder_demo"] = True
    if reason == "missing":
        p.grant.return_value = None
    if reason == "exhausted":
        p.grant.return_value = Grant(rig.case.binding, 0)
    if reason == "scope":
        p.plan.return_value["steps"][0]["files"][0]["path"] = "elsewhere.py"
    if reason in ("no_failure", "unisolated"):
        report = p.observe(rig.case, None)
        report.update({"result": "exact_greeting"} if reason == "no_failure" else {"isolated": False})
        p.observe.side_effect = None
        p.observe.return_value = report
    assert RepairGate(rig.db, p).review(rig.case).state == "blocked"
    p.preview.assert_not_called()


@pytest.mark.parametrize("reason", [
    "stub", "scope", "demo", "base", "late_stop", "guard", "not_evaluated", "pass_before",
    "wrong_case", "candidate_id", "patch_ref", "fixture_revision", "criterion_ids", "empty",
])
def test_bad_candidate_never_eligible(rig, reason):
    response = rig.ports.preview.return_value
    if reason == "stub":
        response.stubbed = True
    elif reason == "scope":
        response.patch_preview = PATCH.replace("hello.py", "other.py")
    elif reason == "demo":
        response.raw["demo"] = True
    elif reason == "base":
        response.raw["base_commit"] = "0" * 40
    elif reason == "late_stop":
        def revoke(*args):
            rig.ports.stopped.return_value = True
            return rig.verdict

        rig.ports.replay.side_effect = revoke
    elif reason == "guard":
        rig.verdict["guards"][0]["unchanged"] = False
    elif reason == "not_evaluated":
        rig.verdict.update(evaluated=False, status="not_evaluated")
    elif reason == "pass_before":
        rig.verdict["baseline"] = "pass"
    elif reason == "wrong_case":
        rig.verdict["case_id"] = digest("substituted")
    elif reason == "empty":
        rig.verdict["guards"] = []
    else:
        rig.verdict[reason] = digest("other")
    gate = RepairGate(rig.db, rig.ports)
    assert gate.review(rig.case).state == gate.review(rig.case).state == "blocked"
    rig.ports.preview.assert_called_once()


def test_seeded_patch_with_independent_replay(rig, tmp_path):
    lr = pytest.importorskip("langreplay.lm_replay")
    from langreplay.cases import Case as ReplayCase, save_case
    from langreplay.config import Config
    from langreplay.model import Trace
    from langreplay.replay import replay
    from langreplay.store import Store
    from langreplay.targets import TargetResult

    cfg = Config(root=tmp_path)
    store = Store(cfg.store_dir)
    originals = []
    for key, role, text, expected in [
        ("fix", "fix", "wrong", "Hello, stdio World!"),
        ("control", "guard", "unchanged", "unchanged"),
    ]:
        trace = Trace(id=key, input={"case": key}, output=text)
        originals.append(trace)
        store.save_trace(trace)
        rule = {"id": "output", "check": "contains", "value": expected, "approved_by": "reviewer"}
        save_case(ReplayCase(key, role, trace=key, title="fixture", criteria=[rule],
                             evidence_hash=trace.evidence_hash()), cfg.cases_dir)
    pin = lr.fixture_revision(cfg, "fix")
    case = replace(rig.case, fixture_revision=pin)
    rig.ports.grant.return_value = Grant(case.binding, 1)
    directory = tmp_path / "disposable"
    directory.mkdir()
    source = directory / "hello.py"
    source.write_text('greeting = "wrong"\n')
    recordings = {}
    observation = rig.ports.observe.side_effect

    def observe(current, patch):
        labels = {"fixture_revision": pin, "base_commit": current.base_commit}
        role = "candidate" if patch else "baseline"
        if patch:
            workspace.apply_patch(directory, patch)
            labels["patch_ref"] = digest(patch)
        # Read the seeded string as data. The proposed Python file is never executed.
        text = json.loads(source.read_text().split(" = ")[1])

        def local(data, context):
            return TargetResult(output=text if data["case"] == "fix" else "unchanged")

        target = SimpleNamespace(config={}, name="fixture", environment="test", run=local)
        run_id = replay(originals, target, store, role=role, build={"labels": labels})
        recordings[role] = run_id
        report = observation(current, patch)
        report["result"] = "exact_greeting" if text == "Hello, stdio World!" else "wrong_greeting"
        report["run_ref"] = ref("run", run_id)
        return report

    def check(current, patch_ref):
        return lr.export_verdict(
            cfg, store, case_id="fix", fixture_revision=pin, base_commit=current.base_commit,
            patch_ref=patch_ref, baseline_id=recordings["baseline"], candidate_id=recordings["candidate"],
        )

    rig.ports.observe.side_effect = observe
    rig.ports.replay.side_effect = check
    assert RepairGate(rig.db, rig.ports).review(case).state == "eligible"
    rig.ports.preview.assert_called_once()
