# Runtime overview

Open Is → configuration → overview. Existing preview, content, settings and firmware controls remain. The new area reads local snapshots only: refreshing it does not fetch remote sources or invoke a model.

The App version comes from an authenticated native process report, valid for 60 seconds. Backend 1.1.0 is not the App version. Device build and announcement capability come only from a verified-image USB network receipt. Unknown capability remains unknown. Device contact means the latest such receipt, not continuous heartbeat or physical screen proof. Cloud readback has its own recorded completion time; missing legacy timestamps remain unknown.

News, gold and announcements have distinct source-data and last-check times, results and reasons. Announcement states distinguish original verification, queued analysis, analysis failure, no active event, selected event, publication failure, cloud readback and matching device receipt. A personal received confirmation is local user evidence, not automatic arrival or a fault. Saved analysis stage/rule/field are shown without inventing missing legacy details.

Remote query buttons use the existing throttles, schedule and durable budgets. Announcement analysis can incur model usage when enabled. Busy or paused controls reject duplicate/new work; failures provide feedback without deleting prior content. News generation stays in content management. Narrow layouts stack vertically; details and links are keyboard accessible. Credentials, account/device identities and raw model responses are excluded. No MiSans font or private state is distributed.

In hardware diagnostics, `psram_size_bytes` is the runtime PSRAM heap total (free plus allocated), which may be slightly below nominal capacity. It is neither remaining free memory nor an independent physical-die capacity reading.
