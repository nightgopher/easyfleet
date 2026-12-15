"""Launch one EasyFleet helper with a process-local DNS fallback for its TLS peer."""
import ipaddress
from pathlib import Path
import runpy
import socket
import sys
from urllib.parse import urlsplit


def main():
    _, address, script, url, *rest = sys.argv
    peer = urlsplit(url)
    if (Path(script).name not in ('directories.py', 'mac_metrics.py')
            or peer.scheme != 'https' or not peer.hostname or peer.port != 17443
            or ipaddress.ip_address(address) not in ipaddress.ip_network('100.64.0.0/10')):
        raise SystemExit("Invalid helper or private endpoint")
    original = socket.getaddrinfo

    def resolve(host, port, *args, **kwargs):
        try:
            return original(host, port, *args, **kwargs)
        except socket.gaierror:
            if host != peer.hostname or str(port) != str(peer.port):
                raise
            # Keep urllib's original hostname for SNI and certificate verification.
            return original(address, port, *args, **kwargs)

    sys.argv = [script, url, *rest]
    socket.getaddrinfo = resolve
    runpy.run_path(script, run_name='__main__')


if __name__ == '__main__':
    main()
