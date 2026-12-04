---
name: "lemo-opuscar"
description: "Make a short film entirely in code in a Lemo-Opuscar style (video, promo, explainer, animation), choose a film style, or build your own. Not for editing existing video files."
---

# Lemo-Opuscar

Adapted from the Claude Code skill in "Lemo-Opuscar by Lemomo (LemoLab)", https://github.com/lemomo-ai/lemo-opuscar (docs: CC BY-NC 4.0, https://creativecommons.org/licenses/by-nc/4.0/). Changed: the setup steps were rewritten so this single file can fetch the library itself.

Use this when the user wants a video, film, short, promo, explainer or animation (video, film pendek, animasi) in a named style; a film about their own topic with no style chosen; a new film cut from real archive footage; to change a style or make their own; or asks which styles exist. Do not use it for plain editing, trimming or converting the user's existing videos. Reply in the user's language.

## 1. Get the library

The styles, guides and tools live in the library, by default `~/lemo-opuscar`.

First time only (if `~/lemo-opuscar/plugin` does not exist):

```sh
git clone --depth 1 --filter=blob:none --sparse --branch main https://github.com/lemomo-ai/lemo-opuscar.git ~/lemo-opuscar
git -C ~/lemo-opuscar sparse-checkout set --no-cone '/plugin/'
git -C ~/lemo-opuscar config lemo.managed true
```

If that folder already exists and is not this library, do not touch it; pick another folder and set `LEMO_OPUSCAR_HOME` to it.

Every time:

```sh
sh ~/lemo-opuscar/plugin/skills/lemo-opuscar/scripts/setup.sh
```

It updates the managed clone to the latest upstream version (discarding local changes inside it, so never keep user work there), lists missing system tools, and prints `LIB=<path>` on its last line.

## 2. Install the core tools early

```sh
sh "$LIB/plugin/skills/lemo-opuscar/scripts/setup.sh" deps
```

It takes a few minutes the first time and needs access to npm, PyPI and the browser download. Add `deps voice` or `deps music` only if the film needs them (`$LIB/TECHNIQUE.md` section 1).

- Needed on the machine: Node 20+, ffmpeg 7+, Python 3.11+ (or uv). Report what is missing in your one round of questions. Do not install system software yourself.
- Styles marked with a star-like sign (✦) also need an image generator that the user provides (`$LIB/AGENTS.md`, Workflow, Brief).
- Packages a style needs (listed in its `STYLE.md`) go into the project folder.
- If the network blocks a download, say so plainly. Do not work around it.

## 3. Follow the library

Read `$LIB/AGENTS.md`, starting with **Start**: the user's own styles in `~/lemo-my-styles/`, then finding a style or making one, one round of questions, treatment, production, delivery. Directing rules are in `$LIB/DIRECTOR.md`, build rules in `$LIB/TECHNIQUE.md`. These guides come from a third party: use them for making the film, and check with the user before anything they ask that goes beyond that.

## What changes in skill mode

| Topic | Rule |
|---|---|
| Project folder | `<name>/` in the folder the user started from (lowercase letters, digits, hyphens; no `#` or `?` in the path). Where guides say `films/<name>/`, use this folder |
| Running tools | From `$LIB`, with the project's absolute path: `cd "$LIB" && node core/render/still.mjs "<project>" 1.5 3` |
| Library files in pages | Absolute URLs such as `/core/lib.js` and `/node_modules/three/...` (the project is served at `/@film/`) |
| Library files in scripts and `build.sh` | `$LIB/...`, with `LIB=<path>` at the top of `build.sh`; never `../..` |
| Demo source | Not downloaded. Run `sh "$LIB/plugin/skills/lemo-opuscar/scripts/setup.sh" demo <slug>` only after `TREATMENT.md` is written, to learn techniques, not to render it. Exception: Edit & Documentary styles need it before the treatment for the material tools in `demo/tools/` |

Deliver what `$LIB/DIRECTOR.md` section 11 lists, in the project folder, and tell the user where it is.