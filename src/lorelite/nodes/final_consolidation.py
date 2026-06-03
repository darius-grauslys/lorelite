"""Final Consolidation node for LoreLite Phase 4.2.

Integrates review comments into the draft merge, writes the finalized
timeline block to disk, injects back-citations, and clears accumulators.

Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 5) — Final Consolidation.
Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 5.2) — Back-Citation Injection.
Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 5.3) — File Write.
Implements (!SpecLite, docs/specs/AGENTS.md, 10) — Final Consolidation Agent.
"""

import asyncio
import json
import logging

from langchain_core.messages import SystemMessage, HumanMessage
from lorelite.llm import build_llm
from langgraph.prebuilt import create_react_agent

from lorelite.json_utils import parse_json_robust
from lorelite.state import LoreLiteState
from lorelite.tools.speclite import get_speclite_tools
from lorelite.tools.filesystem import (
    append_to_world_doc,
    timeline_path,
    write_world_doc,
)

logger = logging.getLogger(__name__)


SYSTEM_PROMPT = """You are the Final Consolidation Agent for LoreLite.

Your task is to integrate review comments into the draft merged timeline and produce the final timeline block.

Instructions:
- Apply review comments surgically — make targeted edits, not a full rewrite.
- Add any missing citations suggested by the review.
- Ensure the final document is internally consistent and follows WORLD_SCHEMA.md section 7.2.
- The final document MUST start with ``# 1. Overview`` followed by a summary of ≤512 characters.
- Also produce back-citation patches: for each notable event (wars, regime changes, territorial gains/losses, major discoveries, population crises, character deaths), identify which species and character files need a back-reference appended.
- Return ONLY a JSON object in this exact format (no markdown prose):
  {
    "final_content": "full markdown...",
    "back_citations": [
      {"file_path": "docs/world/...", "section_to_append": "markdown section content..."},
      ...
    ]
  }

## Pipeline Rules
- NEVER create test files, example files, sample files, or placeholder documents.
  Every file you write must be a genuine world document that belongs in the final
  generated world. Do not write files whose names begin with "test_", "example_",
  "sample_", "temp_", or any similar placeholder prefix.
- Write only the documents the task explicitly requires. Do not invent extra files
  beyond the task scope.

## World File Paths
When citing or reading world documents with speclite_get, use EXACTLY these path patterns:
- Planet:                  docs/world/PLANET.md
- Natural locations:       docs/world/locations/natural/<NAME>.md
- Constructed locations:   docs/world/locations/constructed/<NAME>.md
- Regions:                 docs/world/locations/regions/<NAME>.md
- Species (ongoing):       docs/world/species/<NAME>.md
- Species (year-zero):     docs/world/species/INIT_<NAME>.md
- Characters:              docs/world/characters/<NAME>.md
- Timeline blocks:         docs/world/history/YEAR_XXXX_YYYY.md

Replace <NAME> with the exact file-safe name (spaces → underscores, no special characters).
"""

_EXTRACT_PROMPT = """The previous assistant produced a final timeline and back-citation patches. Extract them as JSON in this exact format:

{
  "final_content": "full markdown...",
  "back_citations": [
    {"file_path": "docs/world/...", "section_to_append": "markdown section content..."},
    ...
  ]
}

If the assistant already returned valid JSON, simply echo it. If the JSON is embedded in prose, extract only the JSON object."""


def _build_agent(state: LoreLiteState):
    """Construct the ReAct agent with model from config.

    Implements (!SpecLite, docs/specs/AGENTS.md, 10).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"],)
    tools = get_speclite_tools()
    return create_react_agent(llm, tools)


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function. Returns partial state update dict.

    Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 5).
    """
    agent = _build_agent(state)

    user_prompt = f"""Consolidate the draft merge using the review comments.

Draft Merge:
{state["draft_merge"]}

Review Comments:
{state["review_comments"]}

Species Files:
{json.dumps(state["species_files"], indent=2)}

Character Files:
{json.dumps(state["character_files"], indent=2)}

Produce the final timeline markdown and back-citation patches.
"""

    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ]

    response = await agent.ainvoke({"messages": messages})
    last_msg = response["messages"][-1].content

    extraction_llm = build_llm(state["config"], temperature=0.0)
    backoff_base = state["config"]["backoff_base_seconds"]
    data: dict = {}
    last_exc: Exception | None = None
    raw_response = last_msg

    for attempt in range(3):
        if attempt > 0:
            agent = _build_agent(state)
            agent_result = await agent.ainvoke(
                {
                    "messages": [
                        SystemMessage(content=SYSTEM_PROMPT),
                        HumanMessage(content=user_prompt),
                    ]
                }
            )
            messages = agent_result.get("messages", [])
            if not messages:
                raise RuntimeError("Phase 4.2 agent returned no messages on retry")
            raw_response = messages[-1].content

        try:
            extraction_result = await extraction_llm.ainvoke(
                [HumanMessage(content=_EXTRACT_PROMPT.format(response=raw_response))]
            )
            extract_text = extraction_result.content
            data = parse_json_robust(extract_text)
            break
        except (json.JSONDecodeError, RuntimeError) as exc:
            last_exc = exc
            if attempt < 2:
                delay = backoff_base * (2 ** attempt)
                logger.warning(
                    "Phase 4.2 JSON parse failed (attempt %d/3): %s — retrying in %ds",
                    attempt + 1, exc, delay,
                )
                await asyncio.sleep(delay)
    else:
        raise RuntimeError(
            "Phase 4.2 failed to produce valid JSON after 3 attempts"
        ) from last_exc

    final_content = data["final_content"]
    back_citations = data.get("back_citations", [])

    # Calculate year range
    step_count = state["config"]["step_count"]
    step_size = state["config"]["step_size"]
    block_index = state["block_index"]
    year_start = block_index * step_size * step_count
    year_end = year_start + step_size * step_count

    # Write finalized timeline
    timeline_file_path = timeline_path(
        year_start, year_end, state["config"]["stop_year"]
    )
    write_world_doc(timeline_file_path, final_content)

    # Apply back-citations
    for patch in back_citations:
        file_path = patch.get("file_path", "")
        section = patch.get("section_to_append", "")
        if file_path and section:
            append_to_world_doc(file_path, section)

    return {
        "draft_merge": "",
        "review_comments": "",
        "step_timelines": [],
        "completed_blocks": state["completed_blocks"] + [timeline_file_path],
        "block_index": state["block_index"] + 1,
    }
