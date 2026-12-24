"""Follow an unreleased local text through a full run with the real adapters.

Only the two provider SDKs are replaced. Search, opening, prompts, output binding
and verification are the production code. All texts are invented.
"""

import json
import logging
from pathlib import Path

import httpx
import pytest
import test_local_corpus
from research_fakes import published
from test_local_corpus import ScriptedChat, document, run, write
from test_tavily_web_agent import FakeClient, page

from abundance_research.adapters import LocalCorpusEvidenceSource
from abundance_research.adapters.local_corpus import PassagesAgent
from abundance_research.adapters.tavily import TavilyWebAgent

# Every sentence of the local text carries its own marker, so a leak of any
# passage is visible, not only a leak of the beginning.
MARKERS = ("CANARYALPHA", "CANARYBRAVO", "CANARYCHARLIE", "CANARYDELTA")
LOCAL_TEXT = (
    "CANARYALPHA lanternfish migration follows moonlight in northern fjords. "
    "Trawl counts from CANARYBRAVO stations were compared over three winters. "
    "Lanternfish stayed 40 metres deeper under a full moon at CANARYCHARLIE. "
    "The CANARYDELTA appendix lists every station."
)
QUERY = "lanternfish migration moonlight fjords"
# The title shares no word with the query. Only the local text can match it.
TITLE = "Vertical movement of small pelagic species during lunar cycles"
DOI = "10.1234/lunar-depth"
ORIGINAL = "https://doi.org/" + DOI
# A short page counts as an abstract and starts another search for the full text.
APPENDIX = "\n\nThe crew noted depth, light and cloud cover at every full hour." * 120
RESULT = "Small pelagic species swam 40 metres deeper during nights with a full moon."
ORIGINAL_PAGE = page(
    ORIGINAL,
    TITLE,
    f"{TITLE}\n\nAda Example. We followed small pelagic species with sonar during three "
    f"winters in two northern fjords. {RESULT}{APPENDIX}",
)
OTHER_PAGE = page(
    "https://repo.example.org/plankton",
    "Plankton layers and lanternfish migration in coastal fjords",
    "Plankton layers and lanternfish migration in coastal fjords\n\nBo Sample. We measured "
    "plankton layers in coastal fjords with nets on forty nights. "
    "The plankton layers followed lanternfish migration only on nights without moonlight.",
)


@pytest.mark.parametrize(
    ("failing", "completes"),
    [
        pytest.param(None, True, id="no-failure"),
        pytest.param("extract", True, id="extract"),
        # An original that opens displaces a local text. Only a work that stays
        # closed shows that its local text never takes the place of the original.
        pytest.param("extract and title search", True, id="original-stays-closed"),
        # A model role is recognized by a key that only its payload contains.
        pytest.param("titles", True, id="screening-model"),
        pytest.param("questions", False, id="reading-model"),
        pytest.param("claim", True, id="verification-model"),
        pytest.param("confirmed_claims", True, id="writing-model"),
    ],
)
async def test_unreleased_text_stays_local_in_a_full_run(
    failing: str | None,
    completes: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("RAG_VECTOR_DIR", str(tmp_path / "vectors"))
    failures: list[str] = []

    class Chat(ScriptedChat):
        def reply(self, payload: dict) -> dict:
            if failing in payload:
                failures.append(str(failing))
                # Provider errors often repeat the request they refused.
                raise RuntimeError(f"provider refused {json.dumps(payload)}")
            return super().reply(payload)

    monkeypatch.setattr(test_local_corpus, "ScriptedChat", Chat)
    timeout = httpx.ReadTimeout(f"no answer for {ORIGINAL}")
    web_failure = failing in ("extract", "extract and title search")
    closed = failing == "extract and title search"
    client = FakeClient(
        # The second search is the title search that replaces a failed extract.
        search=[[OTHER_PAGE], timeout if closed else [ORIGINAL_PAGE]],
        extract=[timeout, timeout] if web_failure else [[ORIGINAL_PAGE]],
    )
    source = LocalCorpusEvidenceSource(
        write(tmp_path, [document("W77", LOCAL_TEXT, license="cc-by", title=TITLE, url=ORIGINAL)])
    )
    # The full text search does see the markers. Otherwise the test proves nothing.
    [hit] = source.retrieve(QUERY)
    assert MARKERS[0] in str(hit)

    web = TavilyWebAgent(client=client)
    chat, events = await run(
        [PassagesAgent([source]), web], [("Does moonlight matter?", QUERY)], opener=web
    )

    # The published report is part of the events.
    outgoing = {
        "model": chat.calls,
        "web": client.calls,
        "events": [event.model_dump_json() for event in events],
        # The production formatter also writes extra fields of a record.
        "logs": (caplog.text, [vars(record) for record in caplog.records], capfd.readouterr()),
    }
    leaks = [
        (channel, marker)
        for channel, content in outgoing.items()
        for marker in MARKERS
        if marker.casefold() in str(content).casefold()
    ]
    assert leaks == []

    # Opening the original by its link proves that the local lead was used.
    extracts = [subject for kind, subject, _ in client.calls if kind == "extract"]
    assert extracts and extracts[0] == [ORIGINAL]
    searches = [subject for kind, subject, _ in client.calls if kind == "search"]
    assert searches == [QUERY, *([f"{TITLE} Ada Example"] if web_failure else [])]
    [screened] = chat.payloads("titles")
    assert TITLE in str(screened)
    # The reading role receives the text of the public original.
    assert any(RESULT in str(payload) for payload in chat.payloads("questions")) is not closed
    assert bool(failures) is (failing is not None and not web_failure)

    if completes:
        data = published(events)
        report = data["report"]
        if closed:
            assert [item["title"] for item in report["evidence"]] == [OTHER_PAGE["title"]]
            return
        [original] = [item for item in report["evidence"] if item["title"] == TITLE]
        assert original["origins"] == ["passages"]
        assert any(original["id"] in claim["evidence_ids"] for claim in report["claims"])
        checked = [
            row["verdict"]
            for row in data.get("claim_checks", [])
            if row["evidence_id"] == original["id"]
        ]
        assert checked == ([] if failing == "claim" else ["supports"])
    else:
        assert events[-1].type == "run.failed"
