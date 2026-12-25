# overhead

**The planes and satellites above your house, in your terminal.** No radio hardware, no account, no API key.

```bash
pipx install git+https://github.com/prawalpokharel/overhead
```

```bash
overhead "Austin, TX"
```

![overhead --demo: a live radar scope of planes, the ISS and Starlink over London](docs/demo.gif)

A live radar scope opens, centred on you. Planes are arrows pointing the way they are flying, coloured by altitude. The space stations and about 150 of the brightest satellites share the same sky, and `--starlink` adds a count and a dot for every Starlink above the horizon. Pick anything with the arrow keys to see what it is, how high it is and where to look.

It shows what public data can see, which is most things but not everything: planes that broadcast their position (ADS-B) within range of a volunteer receiver, and satellites from CelesTrak's "stations" and "100 or so brightest" lists. Planes with no such transmitter, and most of the thousands of faint satellites, are not shown.

No internet handy? `overhead --demo` plays a bundled recording over London and needs no connection. It is a composite: the planes are real traffic recorded on the morning of 4 December 2026, replayed against a real ISS pass that was computed for 15 December from orbit data recorded the same day. The two did not happen at the same moment.

## Install

You need Python 3.9 or newer.

| You have | Run |
| --- | --- |
| [pipx](https://pipx.pypa.io) | `pipx install git+https://github.com/prawalpokharel/overhead` |
| [uv](https://docs.astral.sh/uv/) | `uvx --from git+https://github.com/prawalpokharel/overhead overhead "Austin, TX"` (runs without installing) |
| a clone of this repository | `pipx install .` |

Tested on Python 3.9 and 3.12 on macOS.

### Never used a terminal?

1. **Open one.** On a Mac, press `Cmd`+`Space`, type `Terminal` and press `Enter`. On Windows, open the Start menu, type `PowerShell` and press `Enter`.
2. **Check for Python.** Type `python3 --version` (on Windows, `python --version`) and press `Enter`. If you see `Python 3.9` or a higher number, you have it. If not, install it from [python.org/downloads](https://www.python.org/downloads/), then close the terminal and open it again.
3. **Get pipx**, a small tool that installs programs like this one. Paste each line and press `Enter`. On Windows, type `python` in place of `python3`:

   ```bash
   python3 -m pip install --user pipx
   ```

   ```bash
   python3 -m pipx ensurepath
   ```

   Close the terminal and open it again.
4. **Install and run.** If the first line says git is missing, a Mac will offer to install it for you. On Windows, get it from [git-scm.com](https://git-scm.com/downloads).

   ```bash
   pipx install git+https://github.com/prawalpokharel/overhead
   ```

   ```bash
   overhead --demo
   ```

Press `q` to leave. Then try your own city: `overhead "Your City"`.

## Use

```bash
overhead "Austin, TX"        # a city from the built-in list
overhead 30.27,-97.74        # latitude,longitude always works
overhead -33.87,151.21       # south and west are negative numbers...
overhead 33.87S 151.21E      # ...or write the letters N, S, E, W
overhead --demo              # recorded sky, fully offline
overhead London --once       # print one snapshot and exit (good for screenshots)
```

To find your coordinates, right-click your home in any maps app and copy the two numbers. City names come from a built-in list of about 34,000 towns and cities of 15,000 people or more. You can add a state, province or country (`"Paris, TX"`, `"London, Ontario"`, `"San Jose, Costa Rica"`), and other spellings such as `München` or `Cologne` work for big cities.

### Keys

| Key | Does |
| --- | --- |
| `+` `-` | zoom in and out (5 to 250 nautical miles) |
| `↑` `↓` | pick a plane or satellite. `Esc` lets go and goes back to following the nearest one |
| `f` | filter: everything, planes only, satellites only |
| `v` | switch between radar view and sky dome |
| `n` | labels: none, callsign, callsign and altitude |
| `l` | Starlink dots on or off (needs `--starlink` at start) |
| `g` | include planes on the ground |
| `s` | radar sweep on or off |
| `q` | quit (`Ctrl`+`C` works too) |

### Reading the scope

North is up and you are the `⌂` in the middle.

- **Radar view** (default): planes are placed by their distance along the ground, and the rings are distances. Satellites are far too distant for that, so they are placed by how high they are in your sky: the rim is the horizon and the centre is straight up.
- **Sky dome** (`v`): everything is placed by its angle above the horizon. The centre is straight up and the rim is the horizon.

Both views are drawn like a map, looking down from above: north at the top, **east on the right**, and the compass points are printed around the rim. Printed star charts are mirrored (east on the left) because you hold them over your head. This one is not, so it lines up with the radar view and with a map of your town. To use it outdoors, face the compass point nearest the object and look up by the angle in the "Look" line.

Plane colours: orange is below 10,000 ft, yellow is in between, blue is above 26,000 ft, grey is on the ground. `◉` is the ISS, `◈` another space station, `✦` a bright satellite (bright yellow when you could see it with your own eyes right now).

**Altitude.** The number shown is the plane's pressure (barometric) altitude when it reports one, the same number pilots and air traffic control use, and labels such as `FL320` (flight level, hundreds of feet) are only ever built from it. The detail panel says which kind you are looking at and also gives the GPS height. Planes that report only GPS height are labelled "GPS height". Between updates the altitude is moved along by the plane's reported climb or descent rate.

**Your height.** Angles above the horizon assume you are at sea level. That is fine nearly everywhere, but in a high city a nearby low plane will be drawn a few degrees too high. Fix it with `--elevation`, for example `overhead Denver --elevation 5280ft` or `--elevation 1600m`.

The side panel also tells you when the ISS will next make a pass you can actually see: after dusk or before dawn, while the station itself is still in sunlight. Times are in your computer's time zone.

### Options

```text
--units aviation|metric|imperial   ft/kt/nm (default), m/km/h/km, or ft/mph/mi
--zoom 0-6                         starting range
--view radar|dome                  starting view
--filter all|planes|satellites     starting filter
--starlink                         also download the Starlink list (about 2 MB a day): count and dots
--ground                           include planes on the ground
--source adsb.lol|opensky          where plane positions come from (see the note on OpenSky below)
--interval SECONDS                 seconds between plane updates
--elevation 1600m|5280ft           your height above sea level (default 0)
--no-satellites                    planes only, nothing is downloaded from CelesTrak
--resume-satellites                allow satellite downloads again after CelesTrak refused one
--no-sweep                         no rotating sweep line
--once [--size 120x36]             print a single snapshot and exit
```

## Privacy

- Place names are looked up in a city table shipped inside the package. What you type is never sent anywhere.
- The only thing that leaves your computer is the query the plane service needs: your position **rounded to two decimal places (about 1 km)** plus a radius for adsb.lol, or a bounding box for OpenSky.
- Satellites are computed on your computer. The orbit files downloaded from CelesTrak are the same for everyone and the request contains no location.
- Requests identify the program as `overhead/<version> (+https://github.com/prawalpokharel/overhead)` so the services can see what is calling them. Nothing about you is in it.
- Text that arrives from the network (callsigns, tail numbers, error messages) is stripped of control characters before it is shown, so a hostile record cannot send commands to your terminal.
- No telemetry, no analytics, no account. `--demo` makes no network requests at all.

## Where the data comes from

| Data | Source | Terms |
| --- | --- | --- |
| Planes (default) | [adsb.lol](https://www.adsb.lol), a community network of volunteer receivers | Data under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Keyless use is limited to 500 requests per day per IP address. |
| Planes (`--source opensky`, optional) | [The OpenSky Network](https://opensky-network.org) | **Terms not confirmed.** Its API documentation gives anonymous users 400 credits per day at 10 second resolution, but its terms-of-use page could not be read when this was written. Read [OpenSky's terms](https://opensky-network.org/about/terms-of-use) yourself before using this source. No aircraft type or tail number. |
| Satellite orbits | [CelesTrak](https://celestrak.org) GP data (groups `stations` and `visual`, plus `starlink` only when you pass `--starlink`) | Free to use under its [usage policy](https://celestrak.org/usage-policy.php): one download per update, and automated clients must stop on any error answer and tell a person. |
| City table | [GeoNames](https://www.geonames.org) cities15000, via `geonamescache` | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

Plane data © adsb.lol contributors, ODbL 1.0. The bundled demo recording and one test fixture contain adsb.lol data recorded on 2026-12-04, under the same licence, not MIT: see [NOTICE.md](NOTICE.md). No OpenSky data is included in this repository: the OpenSky test fixture is made up. These credits stay on screen at all times, on their own line.

These limits were read from each service's documentation on 2026-12-04, and CelesTrak's policy again on 2026-12-09. `overhead` is built to stay well inside them:

- **Planes** are requested every 30 seconds by default (45 for OpenSky), never more often than every 10, and the motion in between is drawn by moving each plane along its last known course. At 30 seconds the adsb.lol allowance lasts a little over four hours of viewing a day. The status line shows how many requests are left. Once 60 or fewer adsb.lol requests remain, the gap between requests grows to spread them over the time left, up to ten minutes apart, so a long session can still run out. OpenSky does not say when its allowance resets, so there is no such stretching for it. For both, a "too many requests" answer is obeyed for as long as the service says, and failures back off up to ten minutes. A plane whose last report is more than a minute old is greyed out and marked as a guess, and after two minutes it is removed.
- **Satellite orbits** are downloaded at most once a day per list and kept in a cache folder (`~/Library/Caches/overhead` on macOS, `~/.cache/overhead` on Linux, `%LOCALAPPDATA%\overhead` on Windows). If CelesTrak answers with anything other than success (for example "you already downloaded this update", which can happen when two computers share one internet connection), `overhead` stops downloading, keeps using the saved orbits, and tells you. Nothing is retried on its own. When you have checked that all is well, run `overhead --resume-satellites`. Having no internet connection is not treated as a refusal: the next run simply tries again. If the cache folder cannot be written to, nothing is downloaded at all, because the one-download rule cannot be kept without somewhere to save the result.

If your computer's clock is more than a minute off, the app says so and uses the plane service's time meanwhile.

If you leave the app open all day, raise `--interval`. If you run a receiver and feed adsb.lol you can get a much larger allowance from them.

Not everything that flies is shown. Coverage depends on volunteers' receivers near you, and aircraft without ADS-B transponders do not appear. Never use this for navigation.

## Adding a plane source

Sources live in [`src/overhead/sources`](src/overhead/sources). A source is one small class. A view that crosses the 180° meridian is handled for you: `geo.bounding_boxes` returns two boxes there, and the OpenSky source makes one request for each.

```python
from overhead.sources.base import PlaneSource, Snapshot, get_json

class MySource(PlaneSource):
    name = "mysource"
    attribution = "Plane data: ..."
    default_interval = 30.0   # seconds, chosen from the service's published limits

    def fetch(self, lat, lon, radius_km) -> Snapshot:
        payload, headers = get_json(f"https://example.org/near/{lat:.2f}/{lon:.2f}/{radius_km:.0f}")
        return Snapshot(aircraft=[...], time=payload["now"])
```

Add it to `SOURCES` in `sources/__init__.py` and it appears under `--source`. Services that speak the readsb JSON format can reuse `parse_readsb` from `adsblol.py`. Read a service's terms before adding it, and set the intervals from them.

## How it works

- Plane geometry (distance, bearing, angle above the horizon) is spherical trigonometry in [`geo.py`](src/overhead/geo.py).
- Satellites are propagated with [`sgp4`](https://pypi.org/project/sgp4/) from CelesTrak's OMM elements, rotated into Earth-fixed coordinates and then into your local sky. A low-precision Sun position decides whether a satellite is lit and whether your sky is dark.
- The view is drawn with [Textual](https://textual.textualize.io) and Rich. Rings and the sweep use braille characters, so use a font that has them (most do).

## Development

```bash
git clone https://github.com/prawalpokharel/overhead && cd overhead
python3 -m venv .venv && .venv/bin/pip install --upgrade pip && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

Upgrading pip first matters on older Pythons, such as the 3.9 that ships with macOS, whose pip cannot do this kind of install.

The tests never touch the network: geometry against known distances and bearings, ISS propagation against a published reference position, and API parsing against a recorded adsb.lol response and a made-up OpenSky one.

The keyboard paths (zoom, filter, select, quit) are driven through Textual's test pilot, and one test starts the app on a real pseudo-terminal, types keys and checks that it exits cleanly.

`tools/build_cities.py` rebuilds the city table, `tools/build_demo.py` rebuilds the demo recording, and `tools/record_demo.py` re-records `docs/demo.gif` from that recording (macOS and ffmpeg needed).

## Licence

The code is MIT. See [LICENSE](LICENSE). Data from the services above stays under their own terms, and the data files shipped here are listed with their licences in [NOTICE.md](NOTICE.md).
