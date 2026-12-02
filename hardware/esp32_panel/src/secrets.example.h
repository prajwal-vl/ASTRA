// Copy this file to secrets.h and fill it in. Never share secrets.h or add it to Git.
#pragma once
#define WIFI_NAME "Wokwi-GUEST"          // Wokwi: keep this. Real board: your trusted Wi-Fi name
#define WIFI_PASSWORD ""
#define WIFI_CHANNEL 6                   // Wokwi: 6. Real board: 0 (finds it automatically)
#define RELAY_URL "http://host.wokwi.internal:8090"   // Real board: http://YOUR-COMPUTER-IP:8090
#define DEVICE_ID "esp32-panel"
#define PANEL_KEY "PASTE THE KEY HERE"   // python hardware/panel_relay.py --show-key
