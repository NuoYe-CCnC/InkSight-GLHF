# Forecast v4: expected time, retention and delivery

Public prerelease for Apple Silicon, macOS 26.5+, bundled CPython 3.11.15. Ad-hoc signed, not Apple-notarized. Blank-board and first-use validation remains limited.

Preserves test.29 quota coherence, v3 notices, persistent per-event budgets and private confirmations, and the approved 437×26 bar / 225 and 256 forecast baselines.

- Separates a previous completed round from a new future round within one post. Semantic splits never reset paid-send budgets.
- Parses EOD/end of day with an evidenced timezone; missing zones remain unknown. No author-location or neighbouring-post inference. Approximate targets do not prove delivery.
- An explicit tomorrow plan with unknown timezone uses a conservative civil-date envelope only for LOCAL retention, capped at 72 hours from original publication. Approximate targets allow at most six hours of display grace within the same cap. Recrawls do not extend retention; display expiry is not official completion.
- At most two supplementary check phases per semantic event, subject to the existing one-extra-check-per-Beijing-day limit, daily 06:00 checks, shared HTTP backoff and persistent three-actual-paid-send budget. Cached facts can be reevaluated without a model call.
- Runtime overview explains source evidence, timezone basis, display expiry and removal. Device network history comes only from verified receipts; offline retry times remain unknown.
- Provisioning distinguishes saved configuration, association/IP acquisition and actual data delivery. Authentication/association failures are not automatically labelled a wrong password. Optional bounded Wi-Fi diagnostics default off.

Extended retention requires v4 firmware. Older/unknown devices receive a conservative v2/v3 projection and may expire earlier; no unknown date becomes an invented timestamp. Build firmware locally with personal configuration and legally obtained MiSans. No private configured binary or font is distributed; firmware source and build entry are included in the App/source archive.

Release receipts/manifests document actual validation. Preview, cloud readback, device network receipt and user physical-screen observation are separate. A bounded successful window does not establish a permanent Wi-Fi fix.
