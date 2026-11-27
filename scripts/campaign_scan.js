// Scan the public Content Rewards (Whop) campaign list and score each campaign for your channel.
// Usage: node scripts/campaign_scan.js [out.json]
// Reads only public pages (no login). Briefs and media are behind "Join", so the user pastes them.
const { chromium } = require('playwright');
const fs = require('fs');

const OUT = process.argv[2] || 'home/campaigns.json';
const LISTS = [
  'https://contentrewards.com/c/discover',
  'https://contentrewards.com/c/discover/clipping',
  'https://contentrewards.com/c/discover/gtavi',
];
const OUR_PLATFORMS = ['TikTok', 'Instagram', 'YouTube'];

const money = (s) => {
  const m = String(s || '').replace(/,/g, '').match(/\$?\s*([\d.]+)\s*([KkMm])?/);
  if (!m) return null;
  return parseFloat(m[1]) * (m[2] ? ({ k: 1e3, m: 1e6 })[m[2].toLowerCase()] : 1);
};

function parseCampaign(url, text) {
  const lines = text.split('\n').map((l) => l.trim()).filter(Boolean);
  const i0 = lines.indexOf('All campaigns');
  const L = i0 >= 0 ? lines.slice(i0 + 1) : lines;
  const c = { url, id: url.split('/').pop().split('?')[0], owner: L[0] || '', title: L[1] || '', blurb: L[2] || '' };
  c.accepting = lines.some((l) => /^Accepting clips$/i.test(l));
  c.launched = (lines.find((l) => /^Launched /i.test(l)) || '').replace(/^Launched /i, '');
  const known = ['Gaming', 'Entertainment', 'Music', 'Sports', 'Lifestyle', 'Tech', 'Finance', 'Education', 'Business', 'Beauty', 'Fashion', 'Food', 'Fitness', 'Travel', 'Comedy', 'Podcast', 'Streamer', 'Other'];
  c.category = lines.find((l) => known.includes(l)) || '';
  c.type = lines.find((l) => /^(CPM|Pool|Flat|Bounty|Fixed)$/i.test(l)) || '';
  c.platforms = {};
  for (let i = 0; i < lines.length; i++) {
    const p = ['TikTok', 'Instagram', 'YouTube', 'X', 'Facebook', 'Snapchat', 'Twitch'].find((n) => lines[i] === n);
    if (p && /Per 1K views/i.test(lines[i + 1] || '')) {
      c.platforms[p] = { cpm: money(lines[i + 2]), min: money(lines[i + 4]), max: money(lines[i + 6]) };
    }
  }
  const bi = lines.indexOf('Budget');
  if (bi >= 0) {
    const m = (lines[bi + 1] || '').split('/');
    c.budget_used = money(m[0]); c.budget_total = money(m[1]);
  }
  c.rules_count = Number(((text.match(/Join to unlock (\d+) rule/) || [])[1]) || 0);
  return c;
}

function score(c) {
  const ours = OUR_PLATFORMS.filter((p) => c.platforms[p]);
  const cpm = Math.max(0, ...ours.map((p) => c.platforms[p].cpm || 0));
  const left = (c.budget_total || 0) - (c.budget_used || 0);
  const t = `${c.title} ${c.blurb}`.toLowerCase();
  // What kind of work is it? Your channel makes funny stream / creator moments.
  // NICHE (user, 2026-11-25): streamers and gaming creators only. Everything else is hidden.
  const STREAMERS = /ishowspeed|speed\b|kai cenat|sypher|jynxzi|n3on|adin ross|xqc|skiimask|stream house|clix|bugha|ninja\b|tfue|lacy|duke dennis|fanum|agent ?00|plaqueboymax|caseoh|sketch|marlon|zherka|stableronaldo|ray ?sweat|silky|yourrage|jason\b|rakai|ddg|bobby van riper|brettlifts|boeshi|replays|maddynf|lauren hamden|don'?s raids|raid/;
  const POS = /stream|streamer|twitch|\bkick\b|\birl\b|fortnite|uefn|gta|gaming|gamer|\bgame(play)?s?\b|minecraft|\bsmp\b|roblox|call of duty|warzone|valorant|apex|rocket league|esports|speedrun|\bfps\b|clutch|boss fight/;
  const NEG = /financ|trading|trades?\b|parlay|money|millionaire|coach|mentor|podcast|psycholog|dentist|doctor|\bdr\b|health|lift(ly|s)? |fitness|gym|drama|film|movie|feature|\btv\b|episode|shark tank|pickleball|\bnba\b|baseball|football|soccer|sport|music|song|\bsound\b|audio|album|\btour\b|\bdj\b|edc|concert|perfume|haircare|beauty|fashion|bracelet|energy drink|beverage|\bapp\b|\bai\b|\brx\b|glp|casino|\bbet|1win|vavada|logo|watermark|trailer|\bugc\b|lifestyle|slideshow|eneba|marketplace|faceless|haircare|jewel|comedy special|stand-?up|\bsale\b|black friday|card break|fanatics|ebay|puffco|hologlass|window|\btool\b|hoodrich|clothing|apparel|merch|whethan|bass down low|tokyo girl|remix|artist|label|records/;
  const txt = `${c.title} ${c.blurb} ${c.owner}`.toLowerCase();
  const niche = !NEG.test(txt) && (STREAMERS.test(txt) || POS.test(txt));
  const kind = niche ? 'stream' : 'off-niche';
  const fit = niche ? 1.0 : 0;
  // English-only accounts: campaigns aimed at other-language audiences can't pay out for us.
  const foreign = /fran[cç]ais|\(fr\)|\bfr\b|french|arab|español|espanol|spanish|hablando|latam|deutsch|german|portugu|brasil|\bbr\b|japan|日本|korea|한국|hindi|india|turk|polsk|italian|русск|russian|indonesia|viet|thai/i.test(`${c.title} ${c.blurb} ${c.owner}`);
  const s = foreign || !niche || !c.accepting || !ours.length || left <= 0 ? 0
    : fit * cpm * Math.min(1, left / 2000) * (0.6 + 0.4 * ours.length / 3) * 100;
  return { ...c, ours, cpm, budget_left: left, kind, niche, foreign, score: Math.round(s) };
}


// ---- Vyro (vyro.com/campaigns): public list only; pay shown per 1M views; platforms are icons (not readable).
async function scanVyro(browser) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 2400 } });
  const rows = [];
  try {
    await page.goto('https://vyro.com/campaigns', { waitUntil: 'domcontentloaded', timeout: 45000 });
    await page.click('text=Reject All', { timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(6000);
    for (let i = 0; i < 6; i++) { await page.mouse.wheel(0, 2500); await page.waitForTimeout(1000); }
    const cards = await page.evaluate(() => [...document.querySelectorAll('a[href*="/campaigns/"]')]
      .map((a) => ({ href: a.href, text: a.innerText }))
      .filter((x) => /PER 1M VIEWS|PER 1K VIEWS/i.test(x.text)));
    for (const c of cards) {
      const L = c.text.split('\n').map((l) => l.trim()).filter(Boolean);
      const rateLine = L.findIndex((l) => /^PER 1[MK] VIEWS$/i.test(l));
      const amount = money(L[rateLine - 1]);
      const per1k = /1M/i.test(L[rateLine]) ? amount / 1000 : amount;
      const locked = L.some((l) => /Locked for new posts/i.test(l));
      const title = L[rateLine - 2] && !/^\$/.test(L[rateLine - 2]) ? L[rateLine - 2] : L.find((l, i) => i > 1 && !/•|Per View|Locked|ago$/i.test(l)) || '';
      const base = { url: c.href.split('?')[0], id: 'vyro-' + c.href.split('/').pop().split('?')[0], owner: L[0] || '', title, blurb: '',
        accepting: !locked, launched: L[1] || '', category: '', type: 'CPM',
        platforms: { TikTok: { cpm: per1k }, Instagram: { cpm: per1k }, YouTube: { cpm: per1k } }, budget_total: null, budget_used: null };
      const sc = score(base);
      rows.push({ ...sc, budget_left: null, source: 'vyro', score: sc.accepting && sc.niche && !sc.foreign ? Math.round(per1k * 100) : 0 });
    }
  } catch (e) { console.error('vyro failed', e.message); }
  await page.close();
  const seen = new Set();
  return rows.filter((r) => !seen.has(r.url) && seen.add(r.url));
}

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 3000 } });
  const links = new Set();
  for (const u of LISTS) {
    try {
      await page.goto(u, { waitUntil: 'domcontentloaded', timeout: 45000 });
      await page.waitForTimeout(5000);
      for (let i = 0; i < 8; i++) { await page.mouse.wheel(0, 3000); await page.waitForTimeout(1000); }
      const hs = await page.evaluate(() => [...document.querySelectorAll('a')].map((a) => a.href));
      hs.filter((h) => /\/c\/campaigns\/[0-9a-f-]{36}/.test(h)).forEach((h) => links.add(h.split('?')[0].split('#')[0]));
    } catch (e) { console.error('list failed', u, e.message); }
  }
  console.error(`found ${links.size} campaigns`);
  const urls = [...links];
  const out = [];
  const worker = async () => {
    const p = await browser.newPage();
    while (urls.length) {
      const u = urls.shift();
      try {
        await p.goto(u, { waitUntil: 'domcontentloaded', timeout: 40000 });
        await p.waitForSelector('text=Budget', { timeout: 15000 }).catch(() => {});
        const text = await p.evaluate(() => document.body.innerText);
        out.push(score(parseCampaign(u, text)));
      } catch (e) { console.error('campaign failed', u, e.message); }
    }
    await p.close();
  };
  await Promise.all([1, 2, 3, 4].map(worker));
  out.forEach((c) => { c.source = 'whop'; });
  out.push(...await scanVyro(browser));
  await browser.close();
  out.sort((a, b) => b.score - a.score);
  const rows = out.map((c) => ({
    id: c.id, title: c.title, owner: c.owner, kind: c.kind, category: c.category,
    cpm: c.cpm, max_per_clip: c.source === 'vyro' ? null : Math.max(0, ...c.ours.map((p) => c.platforms[p].max || 0)),
    niche: c.niche, platforms: c.source === 'vyro' ? 'see campaign' : c.ours.join(', '), budget_left: c.budget_left == null ? null : Math.round(c.budget_left), budget_total: c.budget_total,
    launched: c.launched, accepting: c.accepting, score: c.score, url: c.url, blurb: c.blurb, source: c.source || 'whop',
  }));
  fs.writeFileSync(OUT, JSON.stringify(rows, null, 1));
  console.error(`wrote ${rows.length} campaigns to ${OUT}`);
})();
