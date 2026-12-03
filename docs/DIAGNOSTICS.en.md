# Recovery evidence and manual redacted diagnostics

The runtime overview separates publisher activity, cloud directory/upload/readback failures, verified device failure reports and merely stale receipts. Sleeping/offline devices have unknown current state; a host or cloud success is not device connectivity or physical-display proof.

The test.32 firmware keeps an RTC-only bounded ring of24 activity and6 critical failure/retry records (about1KiB), emitting at most12+6 numeric records over the existing image-verified USB path. Records cover slot, scan result/timing, association/IP, window-matched raw disconnect reason, DNS/TLS/HTTP/JSON, the then-planned retry and recovery. No network names, addresses, credentials or free-form errors. Deep sleep preserves the ring; power loss or a non-deep-sleep reset may clear it. No new Flash diagnostic writes, wakeups, remote requests or periodic telemetry. Verbose serial diagnostics remain off by default.

Intentional leave/reason8 and events outside the matching target/window are filtered. The SDK has no enqueue generation: delayed same-target events cannot always be attributed. Raw reasons are observations, not proof of a wrong password. Failure-only receipts never establish successful JSON delivery. Recovery clears current failure and keeps bounded history. The original intermittent home-Wi-Fi cause remains unconfirmed; country/channel/router/retry policies are unchanged.

Expand **Share diagnostic summary** in the overview, preview, then manually export that exact JSON. The server uses an explicit field allowlist. It excludes credentials, tokens, raw account/device identifiers, SSIDs/addresses, absolute paths, provider originals, nested free-form errors and raw state/logs. It reads existing local evidence only, never calls a paid model or automatically uploads anything. Review times/build versions before sharing.

Old/unknown firmware may lack evidence; use matching tools for the longer USB receipt. Dashboard/notice-v4 protocols are unchanged. Another new Mac, a blank board, physical cross-router failover and long-term recovery remain separate validation limits.

Normal upgrades preserve settings and launch choice. App/backend restart invalidates old browser sessions: reopen configuration from Is, then close or reload the old page. Reload does not mint a ticket or bypass local authentication. No root login returns. Accessibility is only for the optional Apple renewal reader, not configuration/collection/publication. Ad-hoc signature changes may require reauthorization; verify the exact final App. Launch stays in the background without opening a webpage.

Back up current data, identify actual hardware/partitions/active slot and update only the verified inactive slot with readback and protected settings. Preserve new records before rollback; do not restore stale NVS or ledgers over them. See the [upgrade procedure](UPGRADE.zh-CN.md).
