"""Constants for UniFi Extras."""

DOMAIN = "unifi_extras"

CONF_FINGERPRINT = "fingerprint"
CONF_SITE = "site"
CONF_APPS = "apps"
CONF_APP_DEVICES = "app_devices"
CONF_WIFI_DEVICES = "wifi_devices"

# The console updates its app counters in uneven bursts, 5 to 45 s apart. Averaging
# over less than about two minutes makes steady traffic look erratic.
AVERAGE_S = 120
# The console's own device families that are phones: "Smartphone" and "Apple iOS
# Device" (an older iPhone was in the latter; iPads are "Tablet").
PHONE_FAMILIES = (9, 12)
# No counter changing anywhere for this long means the console stopped counting.
STALLED_S = 600
