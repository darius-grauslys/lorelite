"""Location Construction node for LoreLite Phase 4.3.

Analyzes a finalized timeline block for constructed locations and writes
new constructed location files with bidirectional citations.

Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 6) — Location Construction Analysis.
Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 6.2) — Constructed Location Files.
Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 6.3) — Back-Citation Updates.
Implements (!SpecLite, docs/specs/AGENTS.md, 11) — Location Construction Agent.
Implements (!SpecLite, docs/specs/WORLD_SCHEMA.md, 4.2) — Constructed Location Schema.
"""

import json
from pathlib import Path

from langchain_core.messages import SystemMessage, HumanMessage
from lorelite.llm import build_llm
from langgraph.prebuilt import create_react_agent

from lorelite.state import LoreLiteState
from lorelite.tools.speclite import get_speclite_tools
from lorelite.tools.filesystem import (
    append_to_world_doc,
    constructed_location_path,
    sanitize_filename,
    timeline_path,
    write_world_doc,
)


SYSTEM_PROMPT = """You are the Location Construction Agent for LoreLite.

Your task is to analyze the finalized timeline block for constructed locations.

Instructions:
- Look for explicit construction (cities, forts, temples, ports, roads, bridges, monuments).
- Look for implicit construction (urbanization from population growth, territorial expansion implying settlements, trade implying market towns or ports).
- Look for character-driven construction (building projects initiated by characters).
- For each found location, produce:
  - name, type, builder_species, builder_character (if any), construction_year, geographic_parent (natural location name), description.
  - A full markdown document following WORLD_SCHEMA.md section 4.2, with:
    - # 1. Overview (≤512 chars)
    - # 2. Construction (builder species, builder character, construction year, citations)
    - # 3. Geography (physical layout, parent natural location citation)
    - # 4. Purpose
    - # 5. Description
  - Citations MUST include: the timeline entry, builder species file, builder character file (if applicable), and parent natural location file.
- Not every block produces constructed locations — return an empty list if none are found.
- Use speclite_get to read the timeline file and any relevant species/character/location files for context.
- Return ONLY a JSON object in this exact format:
  {
    "constructed_locations": [
      {
        "name": "...",
        "type": "...",
        "builder_species": "...",
        "builder_character": "...",
        "construction_year": 123,
        "geographic_parent": "...",
        "content": "full markdown..."
      },
      ...
    ]
  }
"""

_EXTRACT_PROMPT = """The previous assistant produced constructed location data. Extract it as JSON in this exact format:

{
  "constructed_locations": [
    {
      "name": "...",
      "type": "...",
      "builder_species": "...",
      "builder_character": "...",
      "construction_year": 123,
      "geographic_parent": "...",
      "content": "full markdown..."
    },
    ...
  ]
}

If the assistant already returned valid JSON, simply echo it. If the JSON is embedded in prose, extract only the JSON object."""


def _build_agent(state: LoreLiteState):
    """Construct the ReAct agent with model from config.

    Implements (!SpecLite, docs/specs/AGENTS.md, 11).
    """
    llm = build_llm(state["config"], temperature=state["config"]["temperature"],)
    tools = get_speclite_tools()
    return create_react_agent(llm, tools)


async def run(state: LoreLiteState) -> dict:
    """LangGraph node function. Returns partial state update dict.

    Implements (!SpecLite, docs/specs/TIMELINE_MERGE.md, 6).
    """
    step_count = state["config"]["step_count"]
    step_size = state["config"]["step_size"]
    # final_consolidation incremented block_index before this node runs
    block_index = state["block_index"] - 1
    year_start = block_index * step_size * step_count
    year_end = year_start + step_size * step_count
    timeline_file = timeline_path(year_start, year_end, state["config"]["stop_year"])

    agent = _build_agent(state)

    user_prompt = f"""Analyze the following timeline block for constructed locations.

Timeline File: {timeline_file}

Species Files:
{json.dumps(state["species_files"], indent=2)}

Character Files:
{json.dumps(state["character_files"], indent=2)}

Location Files:
{json.dumps(state["location_files"], indent=2)}

Produce constructed location files as specified.
"""

    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=user_prompt),
    ]

    response = await agent.ainvoke({"messages": messages})
    last_msg = response["messages"][-1].content

    extract_llm = build_llm(state["config"], temperature=0.0)
    extract_messages = [
        SystemMessage(content=_EXTRACT_PROMPT),
        HumanMessage(content=last_msg),
    ]
    extract_response = await extract_llm.ainvoke(extract_messages)
    extract_text = extract_response.content

    try:
        data = json.loads(extract_text)
    except json.JSONDecodeError:
        stripped = extract_text.strip()
        if stripped.startswith("```"):
            stripped = stripped.split("```", 2)[1]
            if stripped.startswith("json"):
                stripped = stripped[4:]
            stripped = stripped.strip()
        data = json.loads(stripped)

    constructed_locations = data.get("constructed_locations", [])
    new_paths: list[str] = []

    for loc in constructed_locations:
        name = loc.get("name", "")
        content = loc.get("content", "")
        builder_species = loc.get("builder_species", "")
        builder_character = loc.get("builder_character", "")
        geographic_parent = loc.get("geographic_parent", "")

        if not name or not content:
            continue

        file_path = constructed_location_path(name)
        write_world_doc(file_path, content)
        new_paths.append(file_path)

        # Back-citation to builder species file
        if builder_species:
            species_file = state["species_files"].get(builder_species, "")
            if species_file:
                append_to_world_doc(
                    species_file,
                    f"\n## Constructed Location: {name}\n"
                    f"(!SpecLite, {file_path}, 2)\n",
                )

        # Back-citation to builder character file
        if builder_character:
            character_file = state["character_files"].get(builder_character, "")
            if character_file:
                append_to_world_doc(
                    character_file,
                    f"\n## Constructed Location: {name}\n"
                    f"(!SpecLite, {file_path}, 2)\n",
                )

        # Back-citation to parent natural location file
        if geographic_parent:
            parent_path = f"docs/world/locations/natural/{sanitize_filename(geographic_parent)}.md"
            normalized_parent = Path(parent_path).as_posix()
            found = any(
                Path(lf).as_posix() == normalized_parent
                for lf in state["location_files"]
            )
            if found:
                append_to_world_doc(
                    parent_path,
                    f"\n## Constructed Location: {name}\n"
                    f"(!SpecLite, {file_path}, 3)\n",
                )

    return {
        "constructed_location_files": state["constructed_location_files"] + new_paths,
    }
