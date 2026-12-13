"""The ceiling: the model and effort chosen for the brief are the most any stage uses."""
import json
import shutil

import pytest

from ailoop import ceiling, claude, interview, kit

KIT_LOOP_JSON = kit.source_root() / "kit" / "template" / "loop" / "loop.json"


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "loop").mkdir()
    shutil.copyfile(KIT_LOOP_JSON, tmp_path / "loop" / "loop.json")
    return tmp_path


def routing(proj) -> dict:
    cfg = claude.load_loop_config(proj)
    return {name: (e.get("model"), e.get("effort"))
            for _, name, e in ceiling.entries(cfg)}


def text(proj) -> str:
    return (proj / "loop" / "loop.json").read_text(encoding="utf-8")


def test_the_kit_default_routing_is_what_these_tests_assume():
    cfg = json.loads(KIT_LOOP_JSON.read_text(encoding="utf-8"))
    assert {n: (e["model"], e["effort"]) for _, n, e in ceiling.entries(cfg)} == {
        "harness": ("fable", "xhigh"), "tests": ("opus", "high"), "review": ("fable", "high"),
        "diagnose": ("fable", "high"), "support": ("haiku", "medium"),
        "routine": ("sonnet", "medium"), "complex": ("opus", "high")}


def test_an_opus_ceiling_moves_only_the_fable_stages_to_opus(proj):
    before = text(proj)
    changes = ceiling.apply(proj, "opus", "xhigh")
    assert ceiling.describe(changes) == ["harness: model fable -> opus",
                                         "review: model fable -> opus",
                                         "diagnose: model fable -> opus"]
    r = routing(proj)
    assert r["harness"] == ("opus", "xhigh") and r["review"] == ("opus", "high")
    assert r["tests"] == ("opus", "high") and r["complex"] == ("opus", "high")
    assert r["routine"] == ("sonnet", "medium") and r["support"] == ("haiku", "medium")
    assert ceiling.read(proj) == ("opus", "xhigh")
    # Edited in place: the layout is kept and every other line is untouched.
    after = text(proj)
    assert '"harness":  { "model": "opus",  "effort": "xhigh" },' in after
    changed = [line for line in after.splitlines() if line not in before.splitlines()]
    assert len(changed) == 4 and '"_ailoop_ceiling"' in changed[0]
    assert after.index('"_readme"') < after.index('"_ailoop_ceiling"') < after.index('"roles"')


def test_the_effort_is_a_ceiling_too(proj):
    ceiling.apply(proj, "fable", "high")
    r = routing(proj)
    assert r["harness"] == ("fable", "high")            # xhigh -> high
    assert r["review"] == ("fable", "high") and r["routine"] == ("sonnet", "medium")


def test_a_sonnet_ceiling_still_routes_easy_work_lower(proj):
    ceiling.apply(proj, "sonnet", "medium")
    r = routing(proj)
    for name in ("harness", "tests", "review", "diagnose", "complex"):
        assert r[name] == ("sonnet", "medium")
    assert r["support"] == ("haiku", "medium")           # below the ceiling: kept


def test_the_recommended_choice_leaves_the_kit_routing_as_it_is(proj):
    assert ceiling.apply(proj, "fable", "xhigh") == []
    assert routing(proj)["harness"] == ("fable", "xhigh")
    assert ceiling.read(proj) == ("fable", "xhigh")      # recorded all the same


def test_raising_the_ceiling_gives_back_what_lowering_took(proj):
    kit_routing = routing(proj)
    ceiling.apply(proj, "sonnet", "low")
    ceiling.apply(proj, "fable", "max")
    assert routing(proj) == kit_routing


def test_a_hand_edit_below_the_ceiling_survives_a_change_of_ceiling(proj):
    ceiling.apply(proj, "opus", "xhigh")
    path = proj / "loop" / "loop.json"
    path.write_text(text(proj).replace('"routine": { "model": "sonnet"', '"routine": { "model": "haiku"'),
                    encoding="utf-8")
    ceiling.apply(proj, "fable", "xhigh")
    assert routing(proj)["routine"] == ("haiku", "medium")
    assert routing(proj)["harness"] == ("fable", "xhigh")


def test_a_stage_edited_above_the_ceiling_is_found_and_lowered(proj):
    ceiling.apply(proj, "opus", "high")
    path = proj / "loop" / "loop.json"
    path.write_text(text(proj).replace('"routine": { "model": "sonnet", "effort": "medium"',
                                       '"routine": { "model": "fable", "effort": "max"'),
                    encoding="utf-8")
    assert ceiling.violations(claude.load_loop_config(proj)) == ["routine model fable",
                                                                 "routine effort max"]
    ceiling.apply(proj, "opus", "high")
    assert routing(proj)["routine"] == ("opus", "high")
    assert ceiling.violations(claude.load_loop_config(proj)) == []


def test_names_it_cannot_rank_are_held_to_the_ceiling(proj):
    cfg = claude.load_loop_config(proj)
    cfg["tiers"]["routine"].update(model="claude-sonnet-5-5", advisor="best")
    cfg["tiers"]["complex"].update(model="opusplan", advisor="claude-fable-5-2")
    cfg["roles"]["review"]["model"] = "some-new-model"
    (proj / "loop" / "loop.json").write_text(json.dumps(cfg), encoding="utf-8")   # one line
    ceiling.apply(proj, "opus", "xhigh")
    cfg = claude.load_loop_config(proj)
    assert cfg["tiers"]["routine"]["model"] == "claude-sonnet-5-5"     # a full id, ranked
    assert cfg["tiers"]["routine"]["advisor"] == "opus"                # unknown: capped
    assert cfg["tiers"]["complex"]["model"] == "opusplan"              # opus-ranked: kept
    assert cfg["tiers"]["complex"]["advisor"] == "opus"                # fable: lowered
    assert cfg["roles"]["review"]["model"] == "opus"                   # unknown: capped


def test_a_role_without_an_effort_gets_one_when_the_drivers_default_is_too_high(proj):
    cfg = claude.load_loop_config(proj)
    del cfg["roles"]["tests"]["effort"]                  # the driver would use medium
    (proj / "loop" / "loop.json").write_text(json.dumps(cfg, indent=4), encoding="utf-8")
    ceiling.apply(proj, "opus", "low")
    assert claude.load_loop_config(proj)["roles"]["tests"]["effort"] == "low"


@pytest.mark.parametrize("model,effort", [("gpt-5", "high"), ("opus", "extreme")])
def test_a_ceiling_it_cannot_understand_is_refused(proj, model, effort):
    before = text(proj)
    with pytest.raises(ValueError):
        ceiling.apply(proj, model, effort)
    assert text(proj) == before


def test_a_full_model_id_sets_the_ceiling_by_its_family(proj):
    ceiling.apply(proj, "claude-opus-5-5", "xhigh")
    assert ceiling.read(proj) == ("opus", "xhigh")


def test_the_writer_is_told_the_ceiling(proj):
    assert interview.ceiling_line(proj) == ""
    ceiling.apply(proj, "opus", "high")
    line = interview.ceiling_line(proj)
    assert "opus at high effort" in line and "never name a model above opus" in line


# ------------------------------------------------------------- commands --

def test_the_ceiling_command_shows_and_sets_it(run, project):
    shown = run.ailoop("ceiling", project)
    assert shown.returncode == 0 and "No ceiling yet" in shown.stdout
    assert "harness   fable   xhigh" in shown.stdout

    out = run.ailoop("ceiling", project, "--model", "sonnet", "--effort", "high")
    assert out.returncode == 0, out.stdout
    assert "Ceiling: sonnet at high effort" in out.stdout
    assert "harness: model fable -> sonnet, effort xhigh -> high" in out.stdout
    assert routing(project)["complex"] == ("sonnet", "high")

    shown = run.ailoop("ceiling", project)
    assert "Ceiling: sonnet at high effort" in shown.stdout

    bad = run.ailoop("ceiling", project, "--model", "gpt-5", "--effort", "high")
    assert bad.returncode == 3 and "can't tell how strong" in bad.stdout


def test_the_ceiling_command_fails_when_a_stage_is_above_it(run, project):
    run.ailoop("ceiling", project, "--model", "opus", "--effort", "high")
    path = project / "loop" / "loop.json"
    path.write_text(text(project).replace('"harness":  { "model": "opus"',
                                          '"harness":  { "model": "fable"'), encoding="utf-8")
    out = run.ailoop("ceiling", project)
    assert out.returncode == 1 and "harness model fable" in out.stdout


def test_new_sets_the_ceiling_to_the_interviews_model(run, project):
    out = run.ailoop("new", project, "--chat", "--model", "opus", "--effort", "high",
                     LOOP_CLAUDE_CMD=run.fake_claude(), AILOOP_TEST_WRITE_BOOTSTRAP=1)
    assert out.returncode == 0, out.stdout
    assert "Ceiling: opus at high effort" in out.stdout
    assert routing(project)["harness"] == ("opus", "high")
