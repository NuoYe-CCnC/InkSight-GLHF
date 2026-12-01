import Foundation
import CryptoKit

@main
enum DesktopNativeTest {
    static func main() throws {
        var checks = 0
        func check(_ value: Bool) { precondition(value); checks += 1 }
        let decoder = JSONDecoder()
        func quota(_ percent: Any, stamp: Double = 1000, expiry: Double = 2800,
                   reason: Any = NSNull(), announcements: Any = NSNull()) throws -> MenuQuota? {
            let body: [String: Any] = ["remaining_percent": percent, "last_success_at": stamp,
                "expires_at": expiry, "max_age_seconds": 1800, "reason": reason, "announcements": announcements]
            return try? decoder.decode(MenuQuota.self, from: JSONSerialization.data(withJSONObject: body))
        }
        let now = Date(timeIntervalSince1970: 1100)
        for p in [0, 9, 36, 100] { check(try quota(p)?.label(at: now) == "\(p)%") }
        for p: Any in [-1, 101, true, "36", NSNull()] {
            check(try quota(p)?.label(at: now) ?? "-" == "-")
        }
        check(try quota(36)?.label(at: Date(timeIntervalSince1970: 2800)) == "-")
        check(try quota(36, stamp: 1200)?.label(at: now) == "-")
        check(try quota(36, expiry: 999999)?.label(at: now) == "-")
        check(try quota(36, reason: "account_mismatch")?.label(at: now) == "-")
        func event(_ kind: String, end: Double = 3000) -> [String: Any] {
            ["kind": kind, "status": "pending", "confidence": "explicit",
             "target_at": end, "expires_at": end, "valid_until": end, "published_at": 1000]
        }
        var forecasts: [String: Any] = ["schema_version": 1, "enabled": true,
            "quota_reset": event("quota_reset"), "reset_grant": event("reset_grant", end: 4000)]
        for p in [0, 36, 100] { check(try quota(p, announcements: forecasts)?.label(at: now) == "\(p)%*") }
        check(try quota(NSNull(), reason: "missing_7d", announcements: forecasts)?.label(at: now) == "-*")
        let cached = try quota(36, announcements: forecasts)!
        check(cached.label(at: Date(timeIntervalSince1970: 3000)) == "-*")
        check(cached.label(at: Date(timeIntervalSince1970: 4000)) == "-")
        forecasts["enabled"] = false
        check(try quota(36, announcements: forecasts)?.label(at: now) == "36%")
        var unspecified = event("reset_unspecified")
        unspecified["plan_scope"] = "unspecified"
        unspecified["source_time_zone"] = "PST"
        let generic: [String: Any] = ["schema_version":1,"enabled":true,"reset_unspecified":unspecified]
        check(try quota(NSNull(), reason:"missing_7d", announcements:generic)?.label(at:now) == "-*")
        check(try quota(36, announcements:generic)?.announcements?.detail(at:now)?.contains("适用套餐未说明") == true)
        check(try quota(36, announcements:generic)?.announcements?.detail(at:now)?.contains("原文 PST") == true)
        check(try quota(36, announcements:generic)?.label(at:Date(timeIntervalSince1970:3000)) == "-")
        for invalid: Any in ["bad", true, ["schema_version": true], ["schema_version": 1, "enabled": true, "quota_reset": ["target_at": "bad"]]] {
            check(try quota(36, announcements: invalid)?.label(at: now) == "36%")
        }
        forecasts["enabled"] = true
        forecasts["reset_grant"] = NSNull()
        var malformed = event("quota_reset")
        malformed["published_at"] = 1200
        forecasts["quota_reset"] = malformed
        check(try quota(36, announcements: forecasts)?.label(at: now) == "36%")
        malformed["published_at"] = 1000; malformed["expires_at"] = 3001
        forecasts["quota_reset"] = malformed
        check(try quota(36, announcements: forecasts)?.label(at: now) == "36%")
        var generation = MenuQuotaGeneration()
        let old = generation.begin()!
        let newer = generation.begin()!
        check(!generation.accepts(old)); check(generation.accepts(newer))
        generation.invalidate()  // Backend restart/port change invalidates pending read.
        check(!generation.accepts(newer))
        let quitting = generation.begin()!
        generation.stop()
        check(!generation.accepts(quitting)); check(generation.begin() == nil)
        generation.resume()
        let restored = generation.begin()!
        check(generation.accepts(restored)); check(!generation.accepts(quitting))
        func local(_ id:String?="unit",stamp:Double=1000,valid:Bool=true,reason:String="current",boundary:Double=900)->MenuQuotaLocalContext {
            MenuQuotaLocalContext(identity:id,stamp:stamp,reset:nil,valid:valid,reason:reason,loginBoundary:boundary)
        }
        var store=MenuQuotaStore()
        store.accept(try quota(36,announcements:forecasts)!,context:local(),at:now)
        check(store.label(at:now)=="36%")
        store.transportFailed(context:local(),at:now)
        check(store.label(at:now)=="36%" && store.retrying)
        check(store.label(at:Date(timeIntervalSince1970:2800))=="-")
        store.accept(try quota(0)!,context:local(),at:now)
        store.transportFailed(context:local(),at:now)
        check(store.label(at:now)=="0%")
        store.observe(local("other",valid:false,reason:"account_mismatch",boundary:1101),at:Date(timeIntervalSince1970:1101))
        store.accept(try quota(36)!,context:local(boundary:1102),at:Date(timeIntervalSince1970:1102))
        check(store.label(at:Date(timeIntervalSince1970:1102))=="-")
        store.accept(try quota(40,stamp:1103,expiry:2903)!,context:local(stamp:1103,boundary:1102),at:Date(timeIntervalSince1970:1103))
        check(store.label(at:Date(timeIntervalSince1970:1103))=="40%")
        store.observe(local(stamp:1103,valid:false,reason:"missing_7d"),at:Date(timeIntervalSince1970:1104))
        store.accept(try quota(40,stamp:1103,expiry:2903)!,context:local(stamp:1103),at:Date(timeIntervalSince1970:1105))
        check(store.label(at:Date(timeIntervalSince1970:1105))=="-")
        store.accept(try quota(39,stamp:1106,expiry:2906)!,context:local(stamp:1106),at:Date(timeIntervalSince1970:1106))
        check(store.label(at:Date(timeIntervalSince1970:1106))=="39%")
        store.accept(try quota(39,stamp:1106,expiry:1150)!,context:local(stamp:1106),at:Date(timeIntervalSince1970:1106))
        check(store.label(at:Date(timeIntervalSince1970:1150))=="-")
        store.clear();check(store.label(at:now)=="-")
        var racing=MenuQuotaStore()
        racing.accept(try quota(36)!,context:local(),at:now)
        racing.accept(try quota(36)!,context:local(stamp:1100),at:now)
        check(racing.label(at:now)=="36%")
        racing.accept(try quota(35,stamp:1100,expiry:2900)!,context:local(stamp:1100),at:now)
        check(racing.label(at:now)=="35%")
        // Same real 7D boundary can alternate by one epoch second upstream.
        func ctx(_ stamp:Double=1000,_ reset:Double?=5000,_ reason:String="current",_ id:String?="unit") -> MenuQuotaLocalContext {
            .init(identity:id,stamp:stamp,reset:reset,valid:reason=="current",reason:reason,loginBoundary:900)
        }
        func withReset(_ percent:Int=36,_ stamp:Double=1000,_ reset:Double=5000,_ expiry:Double=2800) throws -> MenuQuota {
            let body:[String:Any] = ["remaining_percent":percent,"last_success_at":stamp,"expires_at":expiry,"max_age_seconds":1800,"resets_at":reset]
            return try decoder.decode(MenuQuota.self,from:JSONSerialization.data(withJSONObject:body))
        }
        var jitter=MenuQuotaStore()
        jitter.accept(try withReset(),context:ctx(),at:now)
        check(!jitter.observe(ctx(1100,5001),at:now));check(jitter.label(at:now)=="36%")
        // Callback source already advanced: don't erase an otherwise valid number.
        jitter.accept(try withReset(),context:ctx(1100,5001),at:now)
        check(jitter.label(at:now)=="36%")
        jitter.accept(try withReset(35,1100,5001,2900),context:ctx(1100,5001),at:now)
        check(jitter.label(at:now)=="35%")
        check(!jitter.observe(ctx(1100,5000),at:now));check(jitter.label(at:now)=="35%")
        jitter.accept(try withReset(34,1101,5001,2901),context:ctx(1100,5001),at:Date(timeIntervalSince1970:1101))
        check(jitter.label(at:now)=="35%")
        check(jitter.cause=="source_stamp_changed")
        // Tolerance is anchored; a sequence of tiny deltas cannot walk indefinitely.
        check(jitter.observe(ctx(1100,5003),at:now));check(jitter.label(at:now)=="-")
        check(jitter.state=="reset_changed")
        jitter.accept(try withReset(0,1100,5003,2900),context:ctx(1100,5003),at:now)
        check(jitter.label(at:now)=="0%")
        // Read errors cannot renew a sample or bypass independently read identity.
        for reason in ["cache_read_failed","health_read_failed"] {
            let partial=ctx(1100,nil,reason)
            check(!jitter.observe(partial,at:now));check(jitter.label(at:now)=="0%")
            jitter.accept(try withReset(0,1100,5003,2900),context:partial,at:now)
            check(jitter.label(at:now)=="0%")
            jitter.transportFailed(context:partial,cause:"loopback_timeout",at:now)
            check(jitter.label(at:now)=="0%")
            check(!jitter.observe(ctx(1100,5003),at:now))
        }
        jitter.observe(ctx(1100,nil,"cache_read_failed","other"),at:now)
        check(jitter.label(at:now)=="-")
        var sleepy=MenuQuotaStore()
        sleepy.accept(try withReset(),context:ctx(),at:now)
        let awake=Date(timeIntervalSince1970:2800)
        check(sleepy.observe(ctx(),at:awake));check(sleepy.label(at:awake)=="-")
        sleepy.transportFailed(context:ctx(),cause:"loopback_timeout",at:awake)
        check(sleepy.label(at:awake)=="-")
        sleepy.accept(try withReset(34,2801,5000,4601),context:ctx(2801),at:Date(timeIntervalSince1970:2801))
        check(sleepy.label(at:Date(timeIntervalSince1970:2801))=="34%")
        check(!MenuQuotaStore.sameWindow(2800,2801,at:awake))
        sleepy.observe(ctx(2801,5000,"identity_unknown",nil),at:awake)
        check(sleepy.label(at:awake)=="-")
        // Real loader: cache/health writes are independent. A lagging health success
        // clock is diagnostic; invalid/missing windows and unreadable auth stay strict.
        let fixture=FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let state=fixture.appendingPathComponent("shared/backend/state")
        try FileManager.default.createDirectory(at:state,withIntermediateDirectories:true)
        defer { try? FileManager.default.removeItem(at:fixture) }
        let auth=fixture.appendingPathComponent("auth.json")
        func write(_ path:URL,_ body:[String:Any]) throws {
            try JSONSerialization.data(withJSONObject:body).write(to:path,options:.atomic)
        }
        try write(auth,["tokens":["account_id":"fixture"]])
        let identity=SHA256.hash(data:Data("fixture".utf8)).map {String(format:"%02x",$0)}.joined().prefix(20).description
        let cache=state.appendingPathComponent("data_cache.json"),health=state.appendingPathComponent("codex_collector_health.json")
        try write(cache,["groups":["ai.codex":["status":"fresh","last_success":1100,"value":["account_key":identity,"source":"mac","duration_minutes":10080,"used_percent":64,"resets_at":5000]]]])
        try write(health,["last_success_at":1000,"last_attempt_at":1000])
        check(MenuQuotaLocalContext.load(runtime:fixture,authURL:auth,at:now).valid)
        try Data("{".utf8).write(to:health)
        check(MenuQuotaLocalContext.load(runtime:fixture,authURL:auth,at:now).reason=="health_read_failed")
        try write(health,["last_success_at":1000,"last_attempt_at":1000])
        try Data("{".utf8).write(to:cache)
        check(MenuQuotaLocalContext.load(runtime:fixture,authURL:auth,at:now).reason=="cache_read_failed")
        try Data("{".utf8).write(to:auth)
        check(MenuQuotaLocalContext.load(runtime:fixture,authURL:auth,at:now).reason=="identity_unknown")
        let base = URL(string: "http://127.0.0.1:18181")!
        let path = "/desktop/config/" + String(repeating: "a", count: 32)
        let ticket = String(repeating: "b", count: 43)  // Synthetic, no production capability.
        let target = DesktopEntry.url(base: base, path: path, ticket: ticket)!
        check(target.path == path && target.host == "127.0.0.1" && target.port == 18181)
        check(target.query == nil && target.fragment == "entry=" + ticket)
        for bad in ["/", "//evil.example", "/desktop/config/bad", path + "?entry=bad", path + "/"] {
            check(DesktopEntry.url(base: base, path: bad, ticket: ticket) == nil)
        }
        check(DesktopEntry.url(base: base, path: path, ticket: "invalid") == nil)
        print("PASS \(checks) native quota/expiry/out-of-order/quit/entry URL checks")
    }
}
