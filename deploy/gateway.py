"""Render locations for the existing private Nginx gateway. No listener changes."""
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text()
ui, mc, address = sys.argv[2:]
if "fleet-workbench" in text:
    raise SystemExit("already configured")
def insert(server, port, location, host):
    global text
    needle = f"listen {port} ssl;\n    server_name {server};"
    assert text.count(needle) == 1
    i = text.index("    location ", text.index(needle))
    compression = "gzip on; gzip_types text/javascript application/javascript text/css; gzip_min_length 1024;" if host == "fleet-workbench" else ""
    text = text[:i] + f"""    location {location} {{
      {compression}
      proxy_pass http://unix:/run/fleet/dispatch.sock:;
      proxy_set_header Host {host};
      proxy_set_header X-Forwarded-Proto https;
      proxy_connect_timeout 3s;
      proxy_read_timeout 48s;
      proxy_buffering off;
    }}
""" + text[i:]
insert(ui, f"{address}:443", r"~ ^/(?:|easyfleet-network\.py|easyfleet-mac\.zip|logo\.svg|manifest\.webmanifest|icon-(?:180|192|512|maskable)\.png|(?:app|icons|dispatch|connect|fleet-config|pwa|sw|rich|format\.min|diagram\.min)\.js|format\.LICENSE\.txt|(?:style|dispatch|mobile)\.css)$", "fleet-workbench")
insert(mc, f"{address}:443", "^~ /_fleet/", "fleet-integration")
insert(mc, f"{address}:17443", "^~ /_directories/", "fleet-directory-peer")
print(text,end="")
