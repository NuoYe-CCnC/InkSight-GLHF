# Public reset notices v3

test.29 combines v3 notices and the test.27 reliability repairs. [中文](CODEX_FORECAST_V3.zh-CN.md). [English downloads](DOWNLOAD.en.md) and [Chinese downloads](DOWNLOAD.zh-CN.md). Host behavior, device capability and physical-screen acceptance are separate; only firmware source is public, with no private configured image.

## Behavior

Trusted first-person statements or verified own-author reply chains can create **Possible grant/reset** notices when a reset type, future cue and intent are explicit, including “perhaps”. Firm commitments use **Expected**. An explicit start with incomplete propagation uses **Rolling out**. Cancellations, delays and stages revise the same verified event. Requests, jokes, hearsay, aggregate predictions and cross-event/author stitching are excluded. Unknown plans may be shown with a menu caveat; an explicitly excluded current plan is hidden. All displayed times use Beijing time. Unverifiable source time zones remain **Time pending**.

Private local availableCount observations are separate. A fresh same-account 2→3 observation reports only the increase and its time, never that a particular notice caused it. Missing/expired baselines, identity changes, out-of-order samples, 2→2, 2→1 and a full weekly quota do not confirm personal delivery. Overlapping notices share a single observation. Account identity/counts never enter public requests or model input. Count-only observations do not create a star, force a page change or add a wakeup.

Daily source checks remain at 06:00 Beijing, with startup/wake catch-up and existing failure backoff. A valid lead may schedule one extra automatic check per Beijing day and event phase: about 15 minutes after a known start/window start, at a deadline if only a deadline exists, or six hours after discovery for a date-only/unknown time. An earlier daily check absorbs that work. Manual requests, concurrent work and restarts share durable reservations. Result checks survive removal of the expired on-screen notice. No new public context means no repeat model analysis; publication retry does not regenerate content.

## Settings and sources

The `codex_announcements` section is editable in the local settings UI and public example configuration. Legacy single-author and manual-settings sections migrate without overwriting explicit enablement or intervals. New users still have remote notices and model analysis disabled.

New settings: `followup_enabled=true`, `followup_start_delay_minutes=15`, `followup_unknown_hours=6`, `source_request_budget=12`, `authors` (up to six stable public identities), `original_fallback_enabled=false`, `official_changelog_enabled=false`. Existing WhenReset/NextReset toggles remain off by default. The request budget is shared across all enabled sources within one source round. Aggregators discover original links/replies only; their forecast dates and statistics cannot become notice fields.

Tibo remains the established trusted source. Andrew Ambrosino (`ajambrosino`, public stable ID `58865213`) is a **candidate**: his own site links the handle and states his OpenAI role, but this fetched timeline did not yield a qualifying own reset announcement. Trust promotion requires identity evidence and an actually captured/verified own reset sample, not merely a changed configuration label.

FxEmbed remains the main transport. Known originals can be held pending and tried through a credential-free, robots-checked original path. Current X robots and the official oEmbed path disallow this agent/path; restrictions are not bypassed. The optional official supplement uses the canonical `https://learn.chatgpt.com/docs/changelog`, anchored dated original entries and an explicit Codex reset/grant predicate. Date-only publication never supplies an invented hour. Scripts are not executed; responses and request counts are bounded. One failed source cannot erase another verified event or be reported as proof of no announcement.

## Display and verification

The usage page places two right-aligned lines above the progress bar, aligned with the remaining/7-day labels; Today uses its compact right footer. Only active public notices produce the Is star and a revalidated link to that event's original. Device schema 3 is required for uncertainty and rollout wording. Old/unknown firmware receives only a safe v2 subset, never a “certain” rewrite of a possible notice. The public package includes firmware source, not an automatically flashed device or a private firmware binary.

Diagnostics separate discovery, recognition, selection, upload, verified cloud GET and event/revision/payload-matched device network receipts. Unknown/legacy receipts and offline devices remain unknown. A cloud readback is not device receipt or physical-screen acceptance. Source identity/observations/receipts are private local state and excluded from source archives. News generation retains its user-configured per-issue send budget (default three); notices do not expand it.

The time-blind replay uses [the November 11 post](https://x.com/thsottiaux/status/2120410480204525936) and its already-existing parent before adding [the later rollout statement](https://x.com/thsottiaux/status/2120999993079451919). The historical 16:45 Beijing discovery time is supplied by the task, not reconstructed from today's HTTP fetch. No historical fixture is published to the user's dashboard and no real paid model is called for acceptance. Brief original-post excerpts remain their author's material, used only as regression evidence.

Approved fixed geometry: every notice schema/phase keeps the bar at x24..461, width437, y270, height26. Notice heading/time use baselines225/256 and right edge461. Fit long text to the actual available width; never shorten the bar to make room.
