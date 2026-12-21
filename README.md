# AI-Generated 3D Animated Shorts

Vertical 2K cartoon history shorts in **Thai and English**, made by directing
AI coding agents. There is no AI video generator: every frame is a 3D scene
written in code (three.js inside Remotion) and rendered on my own PC.

## Watch

| Video | Link |
|---|---|
| **POV: Lee Zii Jia 2021** — first-person badminton rallies, **25K+ views** | [TikTok](https://www.tiktok.com/@yeam061/video/7721454485746322708) |
| **One Sentence** — Stanislav Petrov, 1983: the false missile alarm that could have started World War III | [YouTube Shorts](https://youtube.com/shorts/CF5JwKCC4pk) |
| **POV: Lee Zii Jia** — first-person recreation of rallies from the 2021 All England final | [TikTok](https://www.tiktok.com/@yeam061/video/7713881133791907073) |
| **Lee Zii Jia 2021 highlights edit** | [TikTok](https://www.tiktok.com/@yeam061/video/7714363936677743890) |

| | | | | |
|---|---|---|---|---|
| ![](stills/petrov-1.jpg) | ![](stills/petrov-2.jpg) | ![](stills/petrov-3.jpg) | ![](stills/they-went-up-1.jpg) | ![](stills/they-went-up-2.jpg) |

*Stills from "One Sentence" (Petrov) and "They Went Up" (9/11 from a firefighter's point of view).*

## How it works

I set up a repeatable workflow, then direct Claude Code through it one story at a time.

1. **Facts first.** Every story starts with a fact table: each claim, its source,
   and whether it still needs a second source before posting
   ([example](workflow/example-petrov/fact-check.md)).
2. **Script.** A scene script in an 8-beat formula (hook, build-up, turn, ending
   that loops), plus a separate script for the voice
   ([scene script](workflow/example-petrov/scene-script.md),
   [voice script](workflow/example-petrov/voice-script.md)).
3. **AI voice-over.** A Python script sends the voice script to Gemini TTS block
   by block, supports several speakers, rotates API keys when the quota runs out,
   and trims silences ([tts_generate.py](workflow/system/tts_generate.py)).
4. **3D scenes in code.** The agent writes each shot (characters, world, camera
   moves, lighting) in TypeScript with three.js inside Remotion. Some props and
   scenes are built in Blender through MCP.
5. **Frame-by-frame QA.** Before each render, stills and contact sheets are
   checked against the shot plan, then fixed.
6. **Sound and render.** Synthesized sound effects and music are mixed under the
   voice, and the video is rendered at 2K (1440×2560), with and without subtitles.
7. **English versions** reuse the same shots, retimed to the English voice-over.

## What's in this repository

| Path | What it is |
|---|---|
| `workflow/CLAUDE.md` | Instructions the agent reads in every session: folder rules, steps, quality checks (Thai) |
| `workflow/system/` | Shared system: script templates, typography and colour rules, TTS scripts |
| `workflow/example-petrov/` | One full story: fact table, scene script, voice script |
| `stills/` | Frames from finished videos |

API keys are read from environment variables and are never stored in files.

## Credits

The 3D rendering is based on the open-source (MIT) `cartoon-3d-short` Claude
skill. My work is the stories and fact-checking, the scripts, the voice
pipeline, the workspace system, and directing the agents shot by shot.

## Tech stack

Claude Code, MCP (Blender), Remotion, three.js, TypeScript, Python, Gemini TTS, ffmpeg
