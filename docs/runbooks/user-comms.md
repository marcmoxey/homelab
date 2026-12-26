# Runbook: Telling friends what's happening (user comms)

Friends who know about downtime don't have to guess or text "is it broken?", and I can stay focused on the fix. Every planned change that can interrupt a friend-facing service, and every real outage they'd notice, gets a notice.

**Friend-facing services:** Jellyfin, Seerr, Navidrome, Authentik (sign-in and invitations), Minecraft, and anything behind Caddy.

## Channels

| Channel | Reaches | Use for |
|---|---|---|
| **Moonbase message** (Jellyfin → Dashboard → Plugins → Moonbase → Messages) | Moonfin app users | Every notice |
| **Group text** | Everyone, including the Jellyfin app, smart TVs and Seerr web users | Planned maintenance, and any outage longer than ~10 min |

Moonbase messages live in Jellyfin's appdata (`data/plugins/configurations/Moonfin/`), backed up by restic. If the Moonbase plugin itself is broken, use the group text.

**Backup-channel rule:** if Jellyfin itself is down, Moonfin can't load its messages either. During a Jellyfin, Caddy, DNS or internet outage, **the group text is the primary channel**. When both Pi-holes are down, nobody at home can load anything, so text the household.

## When and how

| Situation | When to post | Colour | How to show it | Show from / Hide after |
|---|---|---|---|---|
| **Planned maintenance** | **24 h before** the window | Yellow/orange | **Open** (pops up once, plus a push) | Show from: now · Hide after: end of window + 1 day |
| **Unplanned outage** | Within **10 min** of confirming friends are affected | Red | **Open** | Hide after: empty (the resolved notice replaces it) |
| **Resolved** | Right after the runbook's Verify step passes | Green | Notify | Hide after: +2 days |
| News or new feature | Any time | White | Notify | Hide after: ~30 days |

Use **Open** only for things that affect people, so pop-ups keep their meaning.

## Templates

### Planned maintenance
**Title:** `Maintenance <Day Mon DD>, <start>–<end> ET`
```markdown
**When:** <Day Mon DD>, <start>–<end> ET
**Affected:** <Movies, shows and requests / Minecraft / ...>
**Why:** <Server updates / new hardware / ...>
**What to do:** Nothing. Anything playing may stop; restart it after <end>.
```

### Outage
**Title:** `<Service> is down`
```markdown
<Streaming / Requests / Minecraft> is down right now. I'm on it.
**Next update:** by <time>.
```
Keep the "next update" promise: if you're still working at that time, post another update even if nothing changed.

### Resolved
**Title:** `All fixed`
```markdown
Back to normal as of <time>. **Cause:** <one plain sentence, e.g. "a DNS server lost power">.
Thanks for your patience!
```
One plain sentence of cause. The technical detail goes in the postmortem.

## Checklists

**Planned change (Window-tagged drills, upgrades, hardware work)**
- [ ] Before: post the maintenance notice 24 h ahead (Moonbase + group text)
- [ ] Do the change inside the window, with the rollback plan ready
- [ ] After: run the runbook's Verify step, then post the resolved notice

**Unplanned outage**
- [ ] Friends affected? Post the outage notice within 10 min (group text first if Jellyfin is down)
- [ ] Update at the time you promised
- [ ] After Verify passes: post the resolved notice
- [ ] Postmortem: fill in the **User comms** section (when posted, which channels, time from detection to first notice)

## Metric

**Time from detection to first notice.** Target: under 10 minutes. It's recorded in each postmortem's User comms section.
