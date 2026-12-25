# Data notices

The code in this repository is under the MIT licence (see `LICENSE`). Some data files
shipped with it come from other projects and are under their own licences, listed here.

## Aircraft positions: adsb.lol (Open Database License 1.0)

These two files contain information from the **adsb.lol** database, which is made available
under the Open Database License (ODbL) 1.0:

| File | What it is |
| --- | --- |
| `src/overhead/data/demo.json.gz` (the `planes` part) | 134 aircraft near London, recorded once from `https://api.adsb.lol/v2/point/...` on 2026-12-04 |
| `tests/fixtures/adsblol_point.json` | 14 aircraft recorded once from the same service on 2026-12-04 |

- Database: adsb.lol, https://www.adsb.lol (© adsb.lol contributors)
- Licence: Open Database License 1.0, https://opendatacommons.org/licenses/odbl/1-0/
- Where adsb.lol states the licence: https://www.adsb.lol/docs/open-data/api and
  https://www.adsb.lol/docs/open-data/historical

Both files are extracts with fields removed and nothing added or altered. They keep only
what aircraft broadcast (address, callsign, position, altitude, speed, track, climb rate,
squawk, emergency state, category, age of the position) plus the registration and type
code adsb.lol publishes with each aircraft. As extracts of an ODbL database they are
themselves offered under ODbL 1.0: you may copy, share and adapt them if you keep this
notice, credit adsb.lol, and share any adapted database under the same licence. The MIT
licence does not apply to these two files.

Live plane data shown by the program comes from the same database and carries the same
credit on screen: "Planes © adsb.lol contributors, ODbL".

## Satellite orbits: CelesTrak

`src/overhead/data/demo.json.gz` (the `satellites_csv` and `starlink_csv` parts) and
`tests/fixtures/stations.csv` / `stations.tle` hold orbital elements downloaded from
CelesTrak, https://celestrak.org, on 2026-12-04.

## City table: GeoNames (CC BY 4.0)

`src/overhead/data/cities.csv.gz` and `countries.csv` are derived from the GeoNames
cities15000 gazetteer, https://www.geonames.org, licensed under Creative Commons
Attribution 4.0, https://creativecommons.org/licenses/by/4.0/. Columns were reduced to
name, alternate names, region, country, latitude, longitude and population.

## OpenSky Network

No OpenSky data is in this repository. `tests/fixtures/opensky_states.json` is made up.
