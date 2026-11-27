# Stream Clipping Kit for Claude Code

Turns long Twitch / Kick / stream VODs into captioned vertical clips (TikTok, Reels, Shorts), adds quiet royalty-free
background music, and schedules them through Buffer. Claude does the work. You just add videos and tap Post on paid clips.

## What you need
- **A Claude plan that includes Claude Code** (Pro or Max), or an Anthropic API key with credits.
  Free Claude accounts can't run Claude Code, so a free account can't use this kit.
- **A GitHub account** (to copy this repo).
- Optional, for posting: a **Buffer** account with your TikTok / Instagram / YouTube connected, and a free **vidIQ**
  account (used to host video files so Buffer can post them). Connect both in Claude under Settings → Connectors.

## Setup (about 10 minutes)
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
