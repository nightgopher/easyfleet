"""Apply to the enrolled HTTPS gateway before the paired login rollout."""
from pathlib import Path
import sys

def render(conf):
    def once(s,anchor,addition):
        if s.count(anchor)!=1:raise ValueError('Unexpected gateway layout')
        return s.replace(anchor,addition+anchor,1)
    if '$fleet_cli_pair' in conf:raise ValueError('Pairing already installed')
    conf=once(conf,'  map $remote_addr $fleet_existing {',r'''  map "$fleet_existing:$arg_fleet_skip:$arg_cli_callback" $fleet_cli_pair {
    default 0;
    ~*^0::http%3A%2F%2F(localhost|127[.]0[.]0[.]1)%3A[0-9]+%2Fcallback$ 1;
  }
''')
    start=conf.index('    listen 100.64.0.1:443 ssl;\n    server_name multica.')
    end=conf.index('\n  }',start)
    block=conf[start:end]
    # Only the internal access check can supply an enrollment. The ordinary
    # proxy locations, including the dedicated runtime listener, strip it.
    anchor='      proxy_pass http://127.0.0.1:17880;'
    if conf.count(anchor)<2:raise ValueError('Missing API upstream')
    conf=conf.replace(anchor,'      proxy_set_header X-Fleet-Enrollment "";\n'+anchor)
    end=conf.index('\n  }',start)
    block=conf[start:end]
    pos=block.index('    location ~ ^/(api/|auth/|ws(?:/|$)) {')
    front=block.index('    location / {',pos)
    api=block[pos:front]
    paired=api.replace('location ~ ^/(api/|auth/|ws(?:/|$)) {','''location ~ ^/auth/fleet-(start|poll)$ {
      satisfy all;
      allow 100.64.0.0/10;
      deny all;
      auth_request /_entry/check;
      auth_request_set $fleet_grant $upstream_http_x_fleet_enrollment;
      client_max_body_size 1k;
      limit_req zone=entry burst=5 nodelay;''').replace('X-Fleet-Enrollment "";','X-Fleet-Enrollment $fleet_grant;')
    login=block[front:].replace('location / {','''location = /login {
      if ($fleet_cli_pair) { return 302 /auth/fleet-device$is_args$args; }''')
    # The CLI checks /health before it creates a profile or opens the browser.
    health=api.replace('location ~ ^/(api/|auth/|ws(?:/|$)) {','location = /health {')
    return conf[:start]+block[:pos]+paired+health+api+login+'\n'+block[front:]+conf[end:]

if __name__=='__main__':print(render(Path(sys.argv[1]).read_text()),end='')
