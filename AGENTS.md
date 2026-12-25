<!-- ops-sync:begin — synced from portolan-sdi/portolan-ops. Edit there, not here. -->
# Portolan agent norms

All agents MUST read this document before starting work, with no exceptions, ever. (Claude Code does not read `AGENTS.md` but imports this file via a one-line `CLAUDE.md`.) Most of this content is synced downstream from `portolan-ops`. Put repo-specific instructions in `AGENTS.md`, never in `CLAUDE.md`, which the sync overwrites.

## Ground rules

Before you start work, read [norms/repos.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md). Also read each norm the task touches: [norms/ci.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/ci.md) for a workflow or CI change, [norms/prose.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/prose.md) for prose you publish, and [norms/docs.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/docs.md) for docs. The [policies](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/) cover contribution, conduct, AI use, and security. Read the policy a task touches. Report a vulnerability as [SECURITY.md](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/SECURITY.md) says.

The [portolan-spec](https://github.com/portolan-sdi/portolan-spec) repo is the absolute ground truth for the Portolan spec. All other tools are downstream of it.

Before documenting any command, flag, or API, verify that it exists.

Use conventional commits always.

All tickets and PRs MUST follow the [templates](https://github.com/portolan-sdi/portolan-ops/blob/main/templates/).

GitHub applies issue forms only in the web UI. With `gh issue create`, write each form field as a `### <field label>` heading, in the form's order. Include each field the selected form requires. When the form has a Priority field, give one of `P0` to `P3` from the [priority rubric](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md#priority). Pass the form's type label with `--label`, and pass the body with `--body-file`.

## Org-wide facts

The canonical homepage is <https://www.portolan-sdi.org/>.

Community discussion happens in the [Portolan Google Group](https://groups.google.com/g/portolan) and the [Portolan channel](https://cloudnativegeo.slack.com/archives/C0A1JBH9529) in Cloud-Native Geo Slack. Planning happens in [org-level GitHub projects](https://github.com/orgs/portolan-sdi/projects/1).

Files between `ops-sync` markers are synced from [portolan-ops](https://github.com/portolan-sdi/portolan-ops). They are overwritten on every sync run. To change one, edit it in portolan-ops.

One canonical home per fact. If a value like a color, URL, or policy line exists in portolan-ops, link to it rather than copying it.
<!-- ops-sync:end -->

## This Repository

The tools and the tracked metadata of a Portolan catalog of the Malaria Atlas
Project's six global accessibility surfaces (travel time to cities 2015,
travel time to healthcare 2019 motorized and walking-only, and the three
friction surfaces), published to Source Cooperative at
`s3://portolan-mirrors/map-accessibility` and served at
<https://data.source.coop/portolan-mirrors/map-accessibility/catalog.json>.
Tracking issue: [portolan-data#129](https://github.com/portolan-sdi/portolan-data/issues/129).
Contact: nissim@radiant.earth.

MAP serves each surface as a zip that its GeoServer builds on request, with
no range requests, so this mirror hosts its own copies: one lossless COG per
surface and one classed RGBA picture per surface, about 4 GB in all.

### Edit the generator, not its output

`tools/build_catalog.py` writes every STAC object, every `README.md` and
`AGENTS.md` under `catalog/`, and the styles. Nothing under `catalog/` is
hand-written. The collections, the surfaces, the papers, MAP's colour ramps,
the class breaks, the thumbnail frames and the documented village live in
`tools/surfaces.json`; `tools/palettes.py` turns the ramps into classes.
Item JSON and `items.parquet` are git-ignored: built and published, never
committed. Thumbnails and `catalog/_assets/icon.png` (`tools/make_icon.py`)
are tracked.

### State

`work/state/state.json` holds the hashes of MAP's CSW and WCS documents, each
GeoTIFF's SHA-256, zip member and header, each COG's size, MD5, header and
statistics, the picture records, the thumbnails, and the outputs of the two
documented recipes. It is published at `sync/state.json`.
`tools/build_catalog.py --from-published` rebuilds the tree from it, with no
download. Never hand-edit it.

The build refuses a state whose picture, thumbnail or recipe output no longer
matches its COG, palette or frame. After changing a palette or a frame in
`tools/surfaces.json`, run `tools/sync.py` (CI: the sync workflow with
force); it redraws only what changed.

If MAP's project page stops linking a mirrored surface, `tools/sync.py` stops
with an error and the sync opens an issue. A download MAP adds is reported
in the run summary (`unmirrored_resources`) and left out until
`tools/surfaces.json` describes it.

### Rebuilding by hand

```bash
.venv/bin/python tools/sync.py --zips work/src --keep   # from zips already in work/src
.venv/bin/python tools/sync.py --full                   # download and hash every zip
```

It needs GDAL's command-line tools (`gdalbuildvrt`, `gdal_translate`,
`gdalwarp`), about 15 GB of disk, and MAP's server: download the zips one at
a time.

### Publishing

CI publishes: `.github/workflows/sync.yml` (weekly; data, catalog, state) and
`.github/workflows/publish.yml` (every push to main while it is the tip;
catalog only), both with the org's OIDC role. To publish by hand from the VM:

```bash
.venv/bin/python tools/upload_data.py --via-proxy --confirm \
  && .venv/bin/python tools/publish.py --via-proxy --confirm \
  && .venv/bin/python tools/publish_state.py --via-proxy --confirm
```

`--via-proxy` writes through the data.source.coop gateway with the AWS
profile `source-coop-proxy` (`credential_process = source-coop creds`). Do
not export `source-coop creds` into the shell: exported keys override the
profile. Order matters: data, then catalog, then state. `tools/publish.py`
and `tools/upload_data.py` run `tools/preflight.py` first and never delete.
This repository does not use `portolan push`.

### Validation

`python3 tests/run_all.py` after a build. `tests/test_doc_queries.py` runs the
documented queries against the published files and compares their output with
the docs.

### Upstream facts that are easy to get wrong

- MAP's file names and page date the healthcare surfaces 2020 (the paper);
  their reference year is 2019 (MAP's records: "nominal year 2019",
  facilities "extracted in mid-2019").
- The friction surfaces cover the oceans (0.00316 min/m, or 0.06 in the
  walking surface); the 2015 friction GeoTIFF declares no nodata, and carries
  partial statistics that `tools/convert.py` replaces.
- The 2015 cities surface is int32; the others are float32.
- Licence: MAP's open access policy says CC BY 3.0 Unported; Google Earth
  Engine lists the same surfaces as CC BY 4.0. This mirror follows MAP.
- Zips have no ETag or Last-Modified and are rebuilt (new timestamps) on
  every request: hash the GeoTIFF member, never the zip.
