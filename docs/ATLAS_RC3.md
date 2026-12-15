# NetOrbit 2026.12.0rc3 installation

1. Back up Home Assistant and the installed NetOrbit integration. Run `sha256sum -c SHA256SUMS.txt` beside `netorbit.zip`.
2. Extract the archive into `custom_components/netorbit` so `manifest.json` is directly inside that directory. Restart Home Assistant and confirm that NetOrbit reports `2026.12.0rc3`.
3. Put the cluster's PEM CA certificate or CA bundle under `/config/netorbit/certs/`. Give the Home Assistant process read access and restrict access to the directory and files. Keep CA private keys out of Home Assistant.
4. Open **Settings → Devices & services → NetOrbit → Configure → Proxmox clusters**. Enter the existing cluster identifier and the full **Private CA certificate file** path, such as `/config/netorbit/certs/cluster-ca.pem`, then save. Leave the URL and token fields empty to keep the saved connection.
5. After the next discovery sweep, open **Virtual** to confirm that the cluster's host and guest observations are fresh. The CA must validate the server's certificate chain. The HTTPS address must match its DNS or IP subject alternative name.

An empty CA field keeps any saved path. Select **Use system trust** to clear it. For a new cluster with no CA file, the collector uses Home Assistant's system trust. If a saved file is removed or becomes unreadable, the cluster's collection fails until the file is restored or the trust setting is changed.

To roll back, stop Home Assistant, reinstall the RC2 integration from commit `80afa347c542b934e26f81e9aecae92e31998555`, and restart. RC2 uses system trust for Proxmox connections.
