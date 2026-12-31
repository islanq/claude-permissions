# Help videos

Each folder holds the story of one video. The finished clips are in the [Help videos release](https://github.com/islanq/claude-permissions/releases/tag/help-videos), not in the repository.

| File | What it holds |
| - | - |
| `<clip>/page.html` | The drawings, one step for each spoken line |
| `<clip>/scene.py` | The spoken lines, and what to click in the app |
| `<clip>/*.png`, `spots.json` | Pictures of the real app with made-up folders, and where its controls are |
| `house.css`, `house.js` | The drawings that all videos share |
| `demo.py` | Tells a story step by step |
| `pictures.py` | Takes the pictures again, for example after the app changes. Windows only, and needs Pillow |

The scenes are written for a separate web page recorder, which is not part of this repository. The voice is Kokoro's `af_heart`. Every spoken line has to agree with the texts in `claude_help.py`. After changing a clip, update its length in `claude_help.py` and in the main README.
