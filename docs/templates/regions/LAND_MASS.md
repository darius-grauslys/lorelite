# LAND_MASS Region Template

Regions of this type represent solid, contiguous geographic landforms on the planet's surface. This includes continents, subcontinents, large islands, archipelagos, peninsulas, and major land-bridge systems.

## Geographic Scope

A LAND_MASS region occupies a substantial surface area with defined coastlines or land boundaries. It may contain internal variation (mountains, plains, deserts, forests) but is treated as a single coherent region for location-generation purposes.

## Required Content

### Overview
Name the landmass and state its dominant character in ≤512 characters. Examples: supercontinent, island chain, polar land-bridge, volcanic archipelago.

### Geography
Describe the landmass's extent, terrain character, major elevational features, and notable geological landmarks. Must cite `PLANET.md` section 5 for planetary placement.

### Climate
Provide temperature ranges, precipitation patterns, seasonal behavior, and any climate zones present within the landmass.

### Location Quota
Set `location_count: N` where N is the number of natural locations to be placed within this landmass. Higher topographic diversity warrants higher quotas.

## Constraints
- Must cite exactly this template in the region file's `# 3. Template` section.
- Must contain a positive integer `location_count`.
- Adjacency section is appended automatically by the pipeline; do not write it.
