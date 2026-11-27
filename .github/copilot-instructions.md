# Stream clipping kit: instructions for the AI agent (Claude Code, GitHub Copilot, or any agent that reads AGENTS.md)

You (the agent) turn long stream VODs into short vertical clips (TikTok, Instagram Reels, YouTube Shorts) and post them.
The person using this kit fills in `config/accounts.json`. Read it first: it names their accounts, what niche each
account covers, their Buffer channel ids and their posting times.

## First run in a fresh machine
- `npm run setup` (or `bash scripts/setup.sh`) installs FFmpeg, yt-dlp, whisper.cpp (base.en), the face model, Node deps and the music library.
- If `config/accounts.json` is missing, help the user make it from `config/accounts.example.json`
  (if the Buffer MCP server is connected, list their Buffer channels to fill in the ids). Never create social or email accounts for them.

## Editing style (follow on every clip)
- 1080x1920. Captions centred at y 1500 (78% down), word-by-word from Whisper. Bangers font for funny clips, Montserrat
  Black for serious ones (fonts in `brand/fonts/`, burn with libass `ass=captions.ass:fontsdir=brand/fonts`).
- Hard cuts only. Reframe by cutting, never animated zooms. No transitions, no serif fonts, no busy graphics.
- Every clip is setup -> payoff. Hold ~1 s on the reaction after the punchline, sound eases out over the last 0.4 s.
- Master to -14 LUFS.
- Background music: after `render.py`, run `python3 scripts/add_music.py IN OUT --text "<caption>" --account "<account>"`.
  It ducks the music ~34 dB under speech and ~22 dB under gameplay-only gaps and adds a few subtle sound effects.
  Put the credit line it prints ("🎵 <track> by Kevin MacLeod (incompetech.com) CC BY 4.0") in every caption and
  YouTube description. Never use copyrighted or Spotify songs.
- AUDIO CHECK before anything is uploaded: `ffmpeg -i clip.mp4 -af volumedetect -f null -`. A mean below -60 dB means
  the clip is silent. That is only OK when a campaign brief says the user adds the sound in the app, and then the to-do
  must say "🔇 ADD SOUND IN THE APP" in the title and first line.
- Lip sync: some VODs drift (webcam behind the mic). For clips with a cam box run
  `python3 scripts/cam_lag.py <section.mp4> <x,y,w,h>` and add `"cam_lag": <seconds>` to the spec when it reports one.

## Clipping pipeline (long video -> finished clips)
1. Put the video in `inbox/` (user upload, or yt-dlp for Twitch/Kick/Drive/Dropbox links. YouTube often blocks
   cloud machines: ask the user to upload instead).
2. `python3 pipeline/analyze.py inbox/<file>` -> `work/<stem>/`: transcript, loudness, motion, scene cuts, thumbnails,
   ranked `candidates.json`. For streams over ~2 h use `scripts/fast_scout.py` first.
3. `python3 pipeline/review.py work/<stem>` makes a frame grid + transcript per candidate. LOOK at every grid and read
   every transcript. Reject weak ones. Aim for 8-15 good clips per long video, plus 1-2 60-90 s TikTok cuts.
4. One spec per clip in `specs/<stem>/<slug>.json` (fields documented at the top of `pipeline/render.py`), then
   `python3 pipeline/render.py specs/<stem>/<slug>.json`.
5. Check each export (a few frames + loudness + audio check) before calling it done. Output goes to `exports/<stem>/`.
6. Route each clip to an account by niche (config `niche`). Never put the same clip on two accounts, and never twice on
   one platform of an account (that includes the same moment filmed from another streamer's camera).

## Posting (Buffer)
Posting needs the Buffer and vidIQ MCP servers. In Claude they are Connectors; in GitHub Copilot add them as MCP servers
(`.vscode/mcp.json` for VS Code agent mode, or the repo's Copilot coding agent MCP settings). Without them, make the clips
and give the user the files + captions to post by hand.

- Unpaid clips: schedule them in Buffer yourself, no approval needed unless the user says otherwise.
  Upload the file to get a public URL (`vidiq_video_upload` with `localFile`, then `sh scripts/vidiq_upload.sh ...`
  with the command it returns; the URL expires after ~7 days, refresh posts scheduled further out). Then Buffer
  `create_post` with `mode customScheduled` and `dueAt` in the account's timezone.
  YouTube: `metadata.youtube {type short, title, categoryId, privacy public, madeForKids false}`.
  Instagram: `metadata.instagram {type reel, shouldShareToFeed true}`.
- Fill each account's `unpaid_grid_et` slots (all platforms of one clip in the same slot), >= 2 h apart, up to ~6 a day.
- Hard limits seen in practice: YouTube allows 5 Shorts per channel per rolling 24 h (keep 3 unpaid, 2 free for paid).
  TikTok blocks an account for 24 h after ~15 API posts in a day: stay at <= 6 per rolling 24 h.
- Anti-spam: every caption unique, 3-5 hashtags, hook first line <= 60 chars that teases instead of spoiling,
  "Clip from <creator>'s stream." credit line. No reposts of the same clip on an account, no engagement botting.
- Keep at least 2 days of posts scheduled per account. When an account runs low, tell the user to add more videos.

## Paid campaigns (Whop Content Rewards, Vyro, Discord deals)
- `node scripts/campaign_scan.js campaigns.json` scans public campaign lists. Only take campaigns in the user's niche
  and in English. Briefs and media need the user's login: they paste them to you; never ask for their passwords.
- The brief is the client's rules: follow its length, captions, tags, sounds and what to clip. It overrides the editing
  style where they conflict (no music unless allowed).
- Paid clips are NEVER auto-posted: get them ready (video, caption, title, submission link) and let the user tap to post,
  because submissions usually have to happen within ~30 minutes of posting. Post each paid clip on whichever account is
  doing best on that platform right now.
- One platform per paid clip unless the brief says the same video may go on several.
- `python3 scripts/paid_plan.py queue.json buffer_posts.json plan.json` picks posting times for paid clips that fit around
  the scheduled unpaid posts and the limits above.

## Talking to the user
- Plain words, no jargon. Short updates. Say clearly when something needs them (and exactly what to tap).
- Tell them right away when something goes wrong: a failed post, a blocked account, a silent clip, a download that failed.
- Ask before changing how things work (posting times, volume, style rules).
