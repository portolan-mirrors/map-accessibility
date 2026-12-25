# MAP friction surfaces (travel speed): agent guide

Read the [catalog agent guide](../AGENTS.md) first: grid, nodata and the item index are there.

- `friction-2015`: minutes needed to cross one metre of the pixel, by the fastest mode in the pixel. float32, no nodata value. MAP resource `Explorer:2015_friction_surface_v1_Decompressed`, reference year 2015, Weiss et al. (2018).
- `friction-motorized-2019`: minutes needed to cross one metre of the pixel, with access to motorized transport. float32, nodata -9999. MAP resource `Explorer:2020_motorized_friction_surface`, reference year 2019, Weiss et al. (2020).
- `friction-walking-2019`: minutes needed to cross one metre of the pixel, on foot only (roads at 5 km/h, water at 1 km/h). float32, nodata -9999. MAP resource `Explorer:2020_walking_only_friction_surface`, reference year 2019, Weiss et al. (2020).
- Units are minutes per metre; km/h = 0.06 / value. Do not average friction to coarsen it for a cost model without thinking: travel time accumulates friction times distance along the path.
- The oceans are valid pixels (see the README). There is no land mask in this collection; use the nodata of a travel-time item as one.
- A least-cost-path tool turns these into travel times to your own destinations. MAP's generic R script, linked from its [project page](https://malariaatlas.org/project-resources/accessibility-to-healthcare/), uses the `gdistance` package for this; a plain distance tool such as `gdal_proximity` ignores the cost and is wrong here.
