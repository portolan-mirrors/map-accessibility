# MAP travel time to cities and to healthcare: agent guide

Read the [catalog agent guide](../AGENTS.md) first: grid, nodata and the item index are there.

- `travel-time-cities-2015`: minutes to travel from the pixel to the nearest city, by the fastest mode MAP's friction surface allows (roads, railways, rivers, walking off-road). int32, nodata -9999. MAP resource `Explorer:2015_accessibility_to_cities_v1.0`, reference year 2015, Weiss et al. (2018).
- `travel-time-healthcare-motorized-2019`: minutes to travel from the pixel to the nearest hospital or clinic, with access to motorized transport. float32, nodata -9999. MAP resource `Explorer:2020_motorized_travel_time_to_healthcare`, reference year 2019, Weiss et al. (2020).
- `travel-time-healthcare-walking-2019`: minutes to travel from the pixel to the nearest hospital or clinic, on foot only, without motorized transport. float32, nodata -9999. MAP resource `Explorer:2020_walking_only_travel_time_to_healthcare`, reference year 2019, Weiss et al. (2020).
- Units are minutes. Divide by 60 for hours.
- Point query: the catalog README's [recipe](../README.md#quick-start-travel-time-from-one-village) samples one pixel per item at Shimshal; it prints travel-time-cities-2015: 432 min; travel-time-healthcare-motorized-2019: 85 min; travel-time-healthcare-walking-2019: 1,045 min.
- To weight by population, aggregate a population count grid (for example WorldPop) to this 30 arc-second grid with a sum (`gdalwarp -r sum`, rasterio `Resampling.sum`; convert a density grid to counts first), so the grids share origin and pixel size. Nearest or average resampling loses most of the people; check that the total is about the same before and after.
