# Stream Clipping Kit for Claude Code

Turns long Twitch / Kick / stream VODs into captioned vertical clips (TikTok, Reels, Shorts), adds quiet royalty-free
background music, and schedules them through Buffer. Claude does the work. You just add videos and tap Post on paid clips.

## Works with
- **Claude Code** (reads `CLAUDE.md` → `AGENTS.md`)
- **GitHub Copilot** (coding agent and VS Code agent mode read `.github/copilot-instructions.md` / `AGENTS.md`;
  `.github/workflows/copilot-setup-steps.yml` installs the toolchain on Copilot's machine)
- Any other agent that reads `AGENTS.md`

## What you need
- **An AI agent that can run commands:** Claude Code (Claude Pro/Max or an API key) **or** GitHub Copilot
  (Copilot Free works in VS Code agent mode with a monthly limit; the Copilot coding agent on github.com needs a paid
  Copilot plan). A plain chat window that can't run commands won't work.
- **A GitHub account** (to copy this repo).
- Optional, for posting: a **Buffer** account with your TikTok / Instagram / YouTube connected, and a free **vidIQ**
  account (used to host video files so Buffer can post them). Connect both in Claude under Settings → Connectors.

## Setup with GitHub Copilot
1. **Use this template** to get your own copy, then open it in VS Code (or a Codespace) with the Copilot extension.
2. Switch Copilot Chat to **Agent** mode and say **"Set this up for me."** It follows `AGENTS.md`.
3. For auto-posting, copy `.vscode/mcp.example.json` to `.vscode/mcp.json` and add the Buffer + vidIQ MCP URLs.
4. Coding agent on github.com: assign it an issue like "Clip the video in inbox/stream.mp4"; the setup workflow
   installs FFmpeg/Whisper first. Add the MCP servers in the repo's Settings → Copilot → Coding agent.

## Setup with Claude Code (about 10 minutes)
1. Click **Use this template** (or **Fork**) on this page to get your own copy.
2. Open Claude Code on the web (claude.ai/code), connect your GitHub, and start a session on your copy.
3. Tell Claude: **"Set this up for me."** It runs `npm run setup` (installs FFmpeg, Whisper, fonts and the music) and
   walks you through `config/accounts.json` (your account names, niches and posting times).
4. Add a long video: upload it, or paste a Twitch / Kick / Google Drive link, and say **"clip this"**.

Everything Claude follows lives in `CLAUDE.md`. Edit it to change the style, the posting times or the rules.

## What's inside
| Folder | What it does |
|---|---|
| `pipeline/` | analyze a VOD (transcript, loudness, motion, faces), review candidates, render clips |
| `scripts/` | background music + SFX, lip-sync check, campaign scanner, paid-clip planner, uploads |
| `brand/fonts/` | caption fonts (Bangers, Montserrat, Poppins; all OFL) |
| `assets/` | sound effects; music downloads on setup (Kevin MacLeod, CC BY 4.0, credit required) |
| `config/` | your accounts and posting times (`accounts.example.json` → `accounts.json`) |

## Good to know
- Only clip creators who allow it, or campaigns that pay you to. Credit the streamer in every caption.
- YouTube blocks downloads from cloud machines, so upload YouTube videos as files.
- Platform limits the kit respects: 5 YouTube Shorts per channel per 24 h, about 6 TikTok API posts per account per 24 h.
