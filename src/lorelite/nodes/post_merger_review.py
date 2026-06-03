"""Post-Merger Review node for LoreLite Phase 4.1.

Reviews the draft merged timeline for consistency issues in species
interactions and character arcs.

Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 4) — Post-Merger Poll.
Implements (!SpecLite, docs/specs/AGENTS.md, 9) — Post-Merger Review Agent.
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

logger = logging.getLogger(__name__)


SYSTEM_PROMPT = """You are the Post-Merger Review Agent for LoreLite.

Your task is to review the draft merged timeline for consistency issues.

Instructions:
- Check species interactions:
  - Missing consequences: if species A's actions should affect species B, ensure B reflects it.
  - Population inconsistencies: deltas should align with described events.
  - Territorial conflicts: overlapping claims must be acknowledged.
  - Technology diffusion: discoveries should logically spread to neighbors or allies.
- Check character arcs:
  - Orphaned characters: active characters not mentioned in any interval.
  - Unresolved arcs: prior expectations not addressed in this block.
  - Cross-species interactions: reflected in both species' narratives.
  - Death consistency: deaths reflected in species population numbers.
- Use speclite_get to read species and character files for full context.
- Return ONLY a JSON object in this exact format (no markdown prose):
  {"comments": [{"target": "species|character", "name": "...", "issue": "...", "suggested_fix": "..."}, ...]}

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

_EXTRACT_PROMPT = """The previous assistant produced review comments. Extract them as JSON in this exact format:

{"comments": [{"target": "species|character", "name": "...", "issue": "...", "suggested_fix": "..."}, ...]}

If the assistant already returned valid JSON, simply echo it. If the JSON is embedded in prose, extract only the JSON object."""


def _build_agent(state: LoreLiteState):
    """Construct the ReAct agent with model from config.

    Implements (!SpecLite, docs/specs/AGENTS.md, 9).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"],)
    tools = get_speclite_tools()
    return create_react_agent(llm, tools)


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function. Returns partial state update dict.

    Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 4).
    """
    agent = _build_agent(state)

    user_prompt = f"""Review the following draft merged timeline.

Draft Merge:
{state["draft_merge"]}

Species Files:
{json.dumps(state["species_files"], indent=2)}

Character Files:
{json.dumps(state["character_files"], indent=2)}

Produce structured review comments.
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
                raise RuntimeError("Phase 4.1 agent returned no messages on retry")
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
                    "Phase 4.1 JSON parse failed (attempt %d/3): %s — retrying in %ds",
                    attempt + 1, exc, delay,
                )
                await asyncio.sleep(delay)
    else:
        raise RuntimeError(
            "Phase 4.1 failed to produce valid JSON after 3 attempts"
        ) from last_exc

    comments = data.get("comments", [])
    serialized_comments = json.dumps(comments, indent=2)
    return {"review_comments": serialized_comments}
