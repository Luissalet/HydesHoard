"""Scripts to rehearse: their blocks, how a voice is followed through them, their tools and what the family sees."""

import pytest

from hyde_hoard.errors import DomainError
from hyde_hoard.scripts import ScriptLibrary, blocks_of
from hyde_hoard.spoken import Follower

TEXT = """# El huerto de la azotea

Buenas tardes a todos. Hoy os traigo una idea muy sencilla.

## Por qué

- La azotea lleva **diez años** vacía.
- Cada verano la última planta pasa de treinta grados. Las plantas bajan esa temperatura.

[pausa 3 s]

## Cuánto cuesta

Doce jardineras y un depósito cuestan novecientos euros. Los pagamos entre los veinte vecinos.

(mira a cámara)

Gracias por escuchar. ¿Alguna pregunta?
"""


@pytest.fixture
def library(tmp_path):
    return ScriptLibrary(tmp_path)


def said(library, script_id, *phrases):
    follower = Follower(library.view(script_id)["blocks"])
    at = 0
    for phrase in phrases:
        follower.hear(phrase, at, at + 400 * len(phrase.split()))
        at += 400 * len(phrase.split()) + 600
    return follower, follower.report(at / 1000)


def test_a_text_becomes_blocks_to_say_with_its_directions_apart(library):
    made = library.create(TEXT)
    assert made["title"] == "El huerto de la azotea" and made["lang"] == "es"
    assert [item["kind"] for item in made["blocks"]] == ["say", "heading", "say", "say", "cue", "heading", "say", "cue", "say"]
    assert made["blocks"][2]["text"] == "La azotea lleva diez años vacía."
    assert made["blocks"][4]["ms"] == 3000 and made["seconds"] > 20
    assert library.text(made["id"]).startswith("# El huerto de la azotea\n\nBuenas tardes")
    assert "pausa" not in library.text(made["id"], "plain")
    assert [item["text"] for item in blocks_of(library.text(made["id"]))][1:] == [item["text"] for item in made["blocks"]]


def test_undo_brings_the_language_back_and_never_takes_the_step_of_another_window(library):
    made = library.create("Hola a todos.\n\nEsto es una prueba.")
    changed = library.settings(made["id"], lang="en")
    assert library.undo(made["id"], revision=changed["revision"])["lang"] == made["lang"] == "es"
    seen = library.view(made["id"])["revision"]
    library.settings(made["id"], title="Lo cambia la otra ventana")
    with pytest.raises(DomainError):
        library.undo(made["id"], revision=seen)
    assert library.view(made["id"])["title"] == "Lo cambia la otra ventana"


def test_a_block_keeps_its_identity_and_every_step_is_undone(library):
    made = library.create(TEXT, target_s=60)
    first, second = made["blocks"][0]["id"], made["blocks"][2]["id"]
    new = library.rewrite(made["id"], library.text(made["id"]).replace("una idea muy sencilla", "una idea sencilla"))
    assert new["blocks"][0]["id"] == first and new["blocks"][0]["text"].endswith("una idea sencilla.")
    library.edit_block(made["id"], second, text="La azotea está vacía.\n\nNadie sube.")
    assert [item["text"] for item in library.view(made["id"])["blocks"]][2:4] == ["La azotea está vacía.", "Nadie sube."]
    library.edit_block(made["id"], second, text="")
    library.add_block(made["id"], "sonríe", kind="cue", after=first)
    library.settings(made["id"], title="La azotea", target_s=None)
    for _ in range(5):
        assert library.view(made["id"])["can_undo"]
        library.undo(made["id"])
    back = library.view(made["id"])
    assert back["target_s"] == 60 and [item["text"] for item in back["blocks"]] == [item["text"] for item in made["blocks"]]
    with pytest.raises(DomainError):
        library.edit_block(made["id"], first, text="x", revision=1)
    library.delete(made["id"])
    assert library.listing()["total"] == 0
    assert library.restore(made["id"])["title"] == made["title"]


def test_a_script_needs_something_to_say(library):
    for text in ("", "# Solo un título", "[pausa]"):
        with pytest.raises(DomainError):
            library.create(text)


def test_the_voice_is_followed_when_it_skips_changes_and_goes_back(library):
    made = library.create(TEXT)
    follower, report = said(library, made["id"], "Buenas tardes a todos hoy os traigo una idea muy sencilla",
                            "la azotea lleva diez años vacía", "eh cada verano la última planta pasa de treinta grados",
                            "doce jardineras y un depósito cuestan novecientos euros", "doce jardineras y un depósito cuestan novecientos euros",
                            "esto lo ponemos entre todos los vecinos", "gracias por escuchar alguna pregunta")
    by_text = {}
    blocks = {item["id"]: item for item in library.view(made["id"])["blocks"]}
    for row in report["sentences"]:
        by_text[blocks[row["block"]]["sentences"][row["index"]]] = row
    assert by_text["Buenas tardes a todos."]["state"] == "said"
    assert by_text["Las plantas bajan esa temperatura."]["state"] == "skipped"
    assert by_text["Doce jardineras y un depósito cuestan novecientos euros."]["times"] == 2
    assert by_text["¿Alguna pregunta?"]["state"] == "said"
    assert follower.place()["done"] and report["fillers"] == {"eh": 1} and report["wpm"] == 150
    assert [item["title"] for item in report["sections"]] == ["Por qué", "Cuánto cuesta"] and all(item["ms"] > 0 for item in report["sections"])


def test_what_was_not_reached_is_not_a_mistake(library):
    made = library.create(TEXT)
    _, report = said(library, made["id"], "buenas tardes a todos hoy os traigo una idea muy sencilla")
    assert (report["said"], report["skipped"]) == (2, 0) and report["unread"] == len(report["sentences"]) - 2


def test_heard_words_stay_with_the_owner(library):
    made = library.create(TEXT)
    _, report = said(library, made["id"], "buenas tardes a todos os traigo una cosa muy muy sencilla",
                     "esta mañana he visto a un vecino regando geranios en el portal")
    library.keep(made["id"], 12, report)
    private, public = library.view(made["id"], private=True)["tries"][0], library.view(made["id"])["tries"][0]
    assert "regando geranios" in private["added"][0]["text"] and any("heard" in row for row in private["sentences"])
    assert "added" not in public and not any("heard" in row for row in public["sentences"])
    library.forget(made["id"], private["id"])
    assert library.view(made["id"])["tries"] == []


def test_one_sentence_is_replaced_by_what_was_really_said(library):
    made = library.create(TEXT)
    library.replace_sentence(made["id"], made["blocks"][0]["id"], 1, "Os traigo una idea.")
    assert library.view(made["id"])["blocks"][0]["text"] == "Buenas tardes a todos. Os traigo una idea."
    library.replace_sentence(made["id"], made["blocks"][0]["id"], 0, "")
    assert library.view(made["id"])["blocks"][0]["text"] == "Os traigo una idea."


def test_a_word_put_in_a_sentence_can_be_kept(library):
    made = library.create("Traed ropa que se pueda manchar. De lo demás me encargo yo.")
    _, report = said(library, made["id"], "traed ropa vieja que se pueda manchar eh de lo demás me encargo yo")
    first, second = report["sentences"]
    assert first["state"] == "said" and first["heard"] == "traed ropa vieja que se pueda manchar"  # a word was put in
    assert "heard" not in second


def test_a_percent_or_underscore_in_a_search_is_looked_for_as_written(library):
    library.create("Sube un 5% este año.", title="Con signo")
    library.create("Sube bastante este año.", title="Sin signo")
    assert [item["title"] for item in library.listing("%")["items"]] == ["Con signo"]
    assert library.listing("_")["total"] == 0
