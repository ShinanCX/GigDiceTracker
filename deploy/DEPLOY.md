# Deploy on the server (Apache + Let's Encrypt)

The tracker runs as a small background service on `127.0.0.1:8080`, which only the server itself can reach.
Apache forwards a new DuckDNS name to it, and certbot adds HTTPS the same way as for the other sites.
The existing sites are not changed.

In the steps below, replace these two values:

- `gigdice.duckdns.org`: the DuckDNS name for the tracker
- `SERVER`: your server's IP address or SSH host

Plan on about 30 minutes.

## 0. DuckDNS name

On duckdns.org, add a new subdomain, for example `gigdice`, and set it to **the same IP as your other sites**.
This server has a fixed IP, so you only need to set it once.

## 1. Copy the project to the server (on your PC)

In the project folder:

```powershell
git archive --format=tar.gz -o gigdice.tar.gz HEAD
scp gigdice.tar.gz root@SERVER:/opt/
```

`git archive` packs only the committed files. Local test games in `data/` are not included.

## 2. Unpack and check (on the server)

```bash
mkdir -p /opt/gigdice && tar -xzf /opt/gigdice.tar.gz -C /opt/gigdice && rm /opt/gigdice.tar.gz
python3 --version              # needs 3.8 or newer
ss -tlnp | grep ':8080 '       # must print NOTHING (port is free)
```

If port 8080 is taken, use a different port, such as 8090, in both `deploy/gigdice.service` and `deploy/gigdice-apache.conf`.

## 3. Control key

The control key is the password for the control panel. Anyone without it can watch the overlay but can't change anything.

```bash
echo "CONTROL_KEY=$(openssl rand -hex 16)" > /etc/gigdice.env
chmod 600 /etc/gigdice.env
cat /etc/gigdice.env           # note the key down
```

## 4. Start the tracker as a service

```bash
cp /opt/gigdice/deploy/gigdice.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now gigdice
systemctl status gigdice --no-pager      # should say "active (running)"
curl -s http://127.0.0.1:8080/health     # should print: ok
```

The service starts again on its own after a reboot or a crash.

## 5. Add the Apache site

```bash
cp /opt/gigdice/deploy/gigdice-apache.conf /etc/apache2/sites-available/gigdice.conf
sed -i 's/GIGDICE_DOMAIN/gigdice.duckdns.org/' /etc/apache2/sites-available/gigdice.conf
a2enmod proxy proxy_http
a2ensite gigdice
apache2ctl configtest          # must say "Syntax OK" - if not, STOP and don't reload
systemctl reload apache2
```

`configtest` checks every site before anything changes. If it reports an error, your running sites keep working as before.

## 6. HTTPS

```bash
certbot --apache -d gigdice.duckdns.org
```

When certbot asks, choose to **redirect** HTTP to HTTPS. It creates `gigdice-le-ssl.conf` like your other sites have and renews the certificate automatically.

## 7. Test

- **Control panel:** on your phone, open `https://gigdice.duckdns.org/control?key=YOUR_KEY` once. The browser remembers the key after that.
- **OBS:** set the browser source URL to `https://gigdice.duckdns.org/overlay`, or use the `?player=1` / `?player=2` / `?show=timer` variants.
- **OBS dock:** `https://gigdice.duckdns.org/control?key=YOUR_KEY`

Tap a die on your phone. The overlay should update within a second. If it only updates after a reload, see the troubleshooting section below.

## Updating later

```powershell
# PC
git archive --format=tar.gz -o gigdice.tar.gz HEAD
scp gigdice.tar.gz root@SERVER:/opt/
```

```bash
# server
tar -xzf /opt/gigdice.tar.gz -C /opt/gigdice && rm /opt/gigdice.tar.gz
systemctl restart gigdice
```

The running game is stored in `/var/lib/gigdice`, so updating keeps it.

## Removing it again

```bash
a2dissite gigdice gigdice-le-ssl; systemctl reload apache2
systemctl disable --now gigdice
```

## Troubleshooting

- **Logs:** `journalctl -u gigdice -n 50` for the tracker, and `/var/log/apache2/gigdice-error.log` for Apache.
- **The overlay only updates after a reload:** something is buffering `/events`. Check that `/etc/apache2/sites-enabled/gigdice-le-ssl.conf` (created by certbot) still has the `flushpackets=on` line.
