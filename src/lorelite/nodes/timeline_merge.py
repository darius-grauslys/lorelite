"""Timeline Merger node for LoreLite Phase 4.

Merges step_count disjoint step timelines into a single coherent narrative
block following chronological ordering and citation propagation rules.

Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 2) — Merge Process.
Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 2.2) — Merge Strategy.
Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 3) — Output Format.
Implements (!SpecLite, docs/specs/AGENTS.md, 8) — Timeline Merger Agent.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 7.2) — Interval Structure.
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


SYSTEM_PROMPT = """You are the Timeline Merger Agent for LoreLite.

Your task is to merge the provided step timelines into a single coherent narrative block covering the year range given in the user prompt.

Instructions:
- Follow chronological ordering — produce one interval subsection per step.
- Each interval must have:
  - A **Species** subsection with a child subsection per species, citing the species file at docs/world/species/<SPECIES>.md.
  - A **Characters** subsection with a child subsection per active character, citing the character file at docs/world/characters/<NAME>.md.
  - An **Events** subsection listing natural and unnatural events.
- Resolve contradictions between character, species, and event sub-phases (e.g., if a flood is described in events but omitted in a species narrative, reconcile them).
- Make cross-species interactions explicit where geographic overlap or trade implies contact.
- Propagate ALL SpecLite citations from the original sub-phase outputs into the merged document.
- Follow the timeline file structure defined in WORLD_SCHEMA.md section 7.2.
- The merged document MUST start with ``# 1. Overview`` followed by a summary of ≤512 characters.
- Return the complete merged markdown document as a JSON object with a single key
  "merged_content" whose value is the full markdown string.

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

_EXTRACT_PROMPT = """The following text is an AI agent's merged timeline narrative. Extract the merged markdown content and return it as a JSON object with a single key "merged_content" whose value is the complete merged markdown string.

If the text is already valid JSON containing "merged_content", echo it exactly. If the JSON is embedded in prose or code fences, extract only the JSON object.

Agent response:
{response}"""


def _build_agent(state: LoreLiteState):
    """Construct the ReAct agent with model from config.

    Implements (!SpecLite, docs/specs/AGENTS.md, 8).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"],)
    tools = get_speclite_tools()
    return create_react_agent(llm, tools)


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function. Returns partial state update dict.

    Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 2).
    """
    step_count = state["config"]["step_count"]
    step_size = state["config"]["step_size"]
    block_index = state["block_index"]
    year_start = block_index * step_count * step_size
    year_end = year_start + step_count * step_size

    agent = _build_agent(state)

    user_prompt = f"""Merge the following {step_count} step timelines into a single coherent narrative block for years {year_start}-{year_end}.

Step Timelines (JSON):
{json.dumps(state["step_timelines"], indent=2)}

Species Files:
{json.dumps(state["species_files"], indent=2)}

Character Files:
{json.dumps(state["character_files"], indent=2)}

Produce the merged markdown timeline document.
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
                raise RuntimeError("Phase 4 agent returned no messages on retry")
            raw_response = messages[-1].content

        try:
            extraction_result = await extraction_llm.ainvoke(
                [HumanMessage(content=_EXTRACT_PROMPT.format(response=raw_response))]  # {response} placeholder
            )
            extract_text = extraction_result.content
            data = parse_json_robust(extract_text)
            break
        except (json.JSONDecodeError, RuntimeError) as exc:
            last_exc = exc
            if attempt < 2:
                delay = backoff_base * (2 ** attempt)
                logger.warning(
                    "Phase 4 JSON parse failed (attempt %d/3): %s — retrying in %ds",
                    attempt + 1, exc, delay,
                )
                await asyncio.sleep(delay)
    else:
        raise RuntimeError(
            "Phase 4 failed to produce valid JSON after 3 attempts"
        ) from last_exc

    merged_content = data["merged_content"]
    return {"draft_merge": merged_content}
