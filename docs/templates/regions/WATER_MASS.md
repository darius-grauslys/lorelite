# WATER_MASS Region Template

Regions of this type represent large bodies of water on the planet's surface. This includes oceans, seas, inland seas, major lakes, deep trenches, and expansive polar ice shelves that are predominantly aquatic in character.

## Geographic Scope

A WATER_MASS region occupies a substantial surface area dominated by water. It may include islands, atolls, coastal shelves, and undersea features, but the defining characteristic is that the region is primarily a body of water.

## Required Content

### Overview
Name the water mass and state its dominant character in ≤512 characters. Examples: ocean, inland sea, polar ice sea, archipelagic sea, deep abyssal basin.

### Geography
Describe the water mass's extent, depth character, salinity (if notable), major currents, and notable aquatic or coastal features. Must cite `PLANET.md` section 5 for planetary placement.

### Climate
Provide temperature ranges, storm patterns, ice coverage behavior (if applicable), and any unique weather phenomena associated with this body of water.

### Location Quota
Set `location_count: N` where N is the number of natural locations to be placed within or around this water mass. Higher coastal complexity or island density warrants higher quotas.

## Constraints
- Must cite exactly this template in the region file's `# 3. Template` section.
- Must contain a positive integer `location_count`.
- Adjacency section is appended automatically by the pipeline; do not write it.
