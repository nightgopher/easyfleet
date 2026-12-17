"""Render a candidate from the existing gateway. Validate with nginx -t before reload."""
from pathlib import Path
import sys

CHECK = """    location = /_entry/check {
      internal;
      auth_request off;
      satisfy all;
      allow all;
      proxy_method GET;
      proxy_pass_request_body off;
      proxy_set_header Content-Length "";
      proxy_set_header Cookie "";
      proxy_set_header Authorization "";
      proxy_pass http://unix:/run/fleet/dispatch.sock:;
      proxy_set_header Host fleet-enroll;
      proxy_set_header X-Fleet-Peer $remote_addr;
    }
"""
PEERS = """    allow 100.64.0.2;
    allow 100.64.0.3;
    allow 100.64.0.5;
    allow 100.64.0.1;
    deny all;"""
JOIN = """    location ~ ^/_entry/(status|join|metrics)$ {
      client_max_body_size 2k;
      limit_req zone=entry burst=12 nodelay;
      proxy_set_header Cookie "";
      proxy_set_header Authorization "";
      proxy_pass http://unix:/run/fleet/dispatch.sock:;
      proxy_set_header Host fleet-enroll;
      proxy_set_header X-Fleet-Peer $remote_addr;
      proxy_set_header X-Fleet-Legacy $fleet_existing;
    }
    location @join { return 302 /join; }
    location = / {
      satisfy any;
      auth_request /_entry/check;
      error_page 403 = @join;
      proxy_pass http://unix:/run/fleet/dispatch.sock:;
      proxy_set_header Host fleet-workbench;
      proxy_set_header X-Forwarded-Proto https;
    }
"""
META = """  # EasyFleet enrollment v1
  limit_req_zone $binary_remote_addr zone=entry:1m rate=2r/s;
  map $remote_addr $fleet_existing {
    default 0;
    100.64.0.1 1;
    100.64.0.2 1;
    100.64.0.3 1;
    100.64.0.5 1;
  }
"""
def once(s,was,new):
    if s.count(was)!=1:
        raise ValueError('Unexpected gateway layout: '+was[:46])
    return s.replace(was,new)

def render(s):
    if 'EasyFleet enrollment v1' in s:
        raise ValueError('Already configured')
    s=once(s,'\nhttp {\n','\nhttp {\n'+META)
    for service in ('easyfleet','multica'):
        start=s.index('    listen 100.64.0.1:443 ssl;\n    server_name '+service+'.hwj123hwj.asia;')
        end=s.index('\n  }',start)
        part=s[start:end]
        if service=='easyfleet':
            part=once(part,PEERS,PEERS+'\n'+CHECK+JOIN)
            part=once(part,'location ~ ^/(?:|easyfleet-network', 'location ~ ^/(?:join|join[.]css|easyfleet-network')
            part=once(part,'(?:app|icons|dispatch|connect|fleet-config','(?:app|icons|dispatch|connect|enroll|join|fleet-config')
            part=once(part,'      proxy_pass http://unix:/run/fleet/dispatch.sock:;\n      proxy_set_header Host fleet-workbench;\n      gzip on;', '''      allow 100.64.0.0/10;
      deny all;
      proxy_pass http://unix:/run/fleet/dispatch.sock:;
      proxy_set_header Host fleet-workbench;
      gzip on;''')
            part=once(part,'location ~ ^/_entry/(status|join|metrics)$ {','location ~ ^/_entry/(status|join|metrics)$ {\n      allow 100.64.0.0/10;\n      deny all;')
            at=part.index('    location / {')
            if 'web.sock' not in part[at:] or part[at:].count('location ')!=1:
                raise ValueError('Unknown legacy routes')
            part=part[:at]+'''    location = /easyfleet-linux.py {
      proxy_pass http://unix:/run/fleet/web.sock:;
      proxy_set_header Host 100.64.0.1:4810;
      proxy_set_header Origin http://100.64.0.1:4810;
    }
    location / { return 404; }'''
        else:
            part=once(part,PEERS,PEERS+'\n    satisfy any;\n    auth_request /_entry/check;\n'+CHECK)
            part=once(part,'location ^~ /_directories/ {','location ^~ /_directories/ {\n      satisfy all;\n      auth_request off;')
        s=s[:start]+part+s[end:]
    return s

if __name__=='__main__':
    print(render(Path(sys.argv[1]).read_text()),end='')
