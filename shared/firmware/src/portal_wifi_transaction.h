#pragma once
// No radio policy or storage ownership here. Connect includes association + IP.
// Capacity is checked before touching the radio; durable state commits last.
enum class PortalWiFiResult { Saved, Full, ConnectionFailed, SaveFailed };
template<class Ops, class Text>
PortalWiFiResult portalWiFiTransaction(Ops &ops,const Text &ssid,const Text &password,const Text &server) {
    if (!ops.canSave(ssid)) return PortalWiFiResult::Full;
    if (!ops.connect(ssid,password)) return PortalWiFiResult::ConnectionFailed;
    if (!ops.save(ssid,password)) return PortalWiFiResult::SaveFailed;
    if (server.length()) ops.saveServer(server);
    return PortalWiFiResult::Saved;
}
