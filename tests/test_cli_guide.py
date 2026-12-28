"""`/guide`, and that what the terminal's guide says exists."""

import asyncio
import json
import os
import re

import pytest

from opalabot import tutorial


def load_guide(lang):
    return tutorial.load_guide(lang, "terminal")


def load_topics(lang):
    return tutorial.load_topics(lang, "terminal")


def get_topic(topic, lang):
    return tutorial.get_topic(topic, lang, "terminal")


def test_both_languages_have_the_same_topics_in_the_same_order():
    assert [t["id"] for t in load_topics("en")] == [t["id"] for t in load_topics("pt")]
    assert all(t["question"] and t["answer"] for lang in ("en", "pt") for t in load_topics(lang))


@pytest.fixture
def guide(monkeypatch, capsys):
    from opalabot import i18n
    from opalabot.cli_guide import cmd_guide

    before = i18n.get_lang()

    def run(*args, lang="en"):
        i18n.set_lang(lang)
        asyncio.run(cmd_guide(None, list(args)))
        return " ".join(capsys.readouterr().out.split())

    yield run
    i18n.set_lang(before)


def test_guide_opens_a_topic_in_the_clis_language(guide):
    assert "How do I undo what the agent did?" in guide("undo")
    assert "Como desfaço o que o agente fez?" in guide("undo", lang="pt")


def test_guide_offers_every_topic_and_leaving_the_menu_prints_nothing(guide, monkeypatch):
    offered = []

    async def pick(_title, options, current=None):
        offered.extend(option[0] for option in options)
        return None

    monkeypatch.setattr("opalabot.terminal.achoose", pick)
    assert guide() == ""
    assert offered == [t["id"] for t in load_topics("en")]


def test_guide_refuses_an_unknown_topic_and_names_the_known(guide):
    out = guide("undoo")
    assert "undoo" in out and "hooks" in out


# ---------------------------------------------------------------------------
# 4. What the guide says exists
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_every_command_the_guide_names_exists(lang):
    """The guide once told people to run `/compile`, which had left the program."""
    import yaml

    from opalabot.cli_commands import _registry

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "assetstore_sources", "skills", "manifest.yaml"), encoding="utf-8") as f:
        skills = set(yaml.safe_load(f)["skills"])
    text = load_guide(lang)
    named = set(re.findall(r"(?:`|^|`/help )(/[a-z][a-z_-]*)", text, flags=re.MULTILINE))
    assert len(named) > 40
    # `/workspace` is a folder in the sandbox.
    unknown = {name for name in named - {"/workspace"}
               if name not in _registry and _registry.alias(name) is None and name[1:] not in skills}
    assert not unknown


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_every_parameter_and_group_the_guide_names_exists(lang):
    from opalabot.config import _MODEL_PARAMS_SCHEMA
    from opalabot.prompt_profiles import FEATURE_IDS

    text = load_guide(lang)
    listed = get_topic("project-settings", lang)["answer"].split("\n- ")[1:]
    parameters = {name for item in listed for name in re.findall(r"`([a-z_]+)", item.split("—")[0])}
    parameters |= set(re.findall(r"/set-model-param ([a-z_]+)", text))
    assert "auto_compact_threshold" in parameters and parameters <= set(_MODEL_PARAMS_SCHEMA)
    table = re.findall(r"^\| `([a-z_]+)` \|", get_topic("tools-features", lang)["answer"], flags=re.MULTILINE)
    assert table == list(FEATURE_IDS)


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_every_topic_the_guide_points_to_exists(lang):
    questions = {t["question"] for t in load_topics(lang)}
    text = " ".join(load_guide(lang).split())
    pointed = set(re.findall(r"(?<!\*)\*([A-Z][^*\"]+\?)\*(?!\*)", text))
    assert len(pointed) >= 10 and pointed <= questions


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_the_json_examples_are_valid_and_the_hook_is_accepted(lang, tmp_path, monkeypatch):
    from opalabot import hooks

    monkeypatch.setenv("OPALABOT_HOME", str(tmp_path))
    examples = [json.loads(e) for e in re.findall(r"```json\n(.+?)```", load_guide(lang), flags=re.DOTALL)]
    [hook] = [e for e in examples if "hooks" in e]
    (tmp_path / "hooks.json").write_text(json.dumps(hook), encoding="utf-8")
    loaded = hooks.load_hooks()
    assert "PreCompact" in str(loaded)


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_the_guide_does_not_describe_the_window(lang):
    text = load_guide(lang)
    for word in ("ActivityBar", "SyncTeX", "Edit Models", "Editar Modelos", "Asset Store",
                 "Project Settings", "Configurações do Projeto"):
        assert word not in text, word
