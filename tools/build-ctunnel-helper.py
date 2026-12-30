#!/usr/bin/env python3
"""Build templates/smartdns-ctunnel from the installer's own C-Tunnel functions.

The admin panel and smartdns-sync write a C-Tunnel tunnel's settings through
that helper; copying the functions rather than writing them again keeps a
tunnel the same whoever sets it. Run it after changing any of them in
tools/installer-logic.sh; --check says whether the helper is current.
"""
import io
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "templates", "smartdns-ctunnel")
s = io.open(os.path.join(HERE, "installer-logic.sh"), encoding="utf-8").read()

def func(name):
    m = re.search(r"^%s\(\) \{\n.*?^\}\n" % re.escape(name), s, re.S | re.M) or \
        re.search(r"^%s\(\) \{[^\n]*\}\n" % re.escape(name), s, re.M)
    assert m, name
    return m.group(0)
def var(name):
    m = re.search(r"^%s=.*$" % re.escape(name), s, re.M); assert m, name
    return m.group(0)
vars_ = ["TUNNEL_LOCAL_HTTPS", "TUNNEL_LOCAL_HTTP", "TUNNEL_LOCAL_API", "TUNNEL_LOCAL_SPOTIFY",
         "TUNNEL_LOCAL_BLIZZARD", "CTUNNEL_L4", "CTUNNEL_PINNED", "CTUNNEL_IFACE", "CTUNNEL_LEGACY", "CTUNNEL_TRANSPORTS",
         "CTUNNEL_USERSPACE", "CTUNNEL_KERNEL_PORT"]
funcs = ["l3_block", "tunnel_token", "ctunnel_transport_ok", "ctunnel_l4", "ctunnel_pinned", "ctunnel_userspace",
         "ctunnel_kernel_port", "ctunnel_needs_port", "ctunnel_profile_lines", "ctunnel_env", "ctunnel_iface_env",
         "ctunnel_wg_keys", "ctunnel_quic_key", "ctunnel_bridge_text"]
own_ports = '''if [ -n "${CTUNNEL_BASE:-}" ]; then
    TUNNEL_LOCAL_HTTPS=$CTUNNEL_BASE
    TUNNEL_LOCAL_HTTP=$((CTUNNEL_BASE + 1))
    TUNNEL_LOCAL_SPOTIFY=$((CTUNNEL_BASE + 2))
    TUNNEL_LOCAL_BLIZZARD=$((CTUNNEL_BASE + 3))
    TUNNEL_LOCAL_API=""
fi
'''
body = "\n".join(var(v) for v in vars_) + "\n" + own_ports + "\n" + "\n".join(func(f) for f in funcs)
helper = '''#!/bin/bash
# smartdns-ctunnel - C-Tunnel's settings for one end of a relay's tunnel, for
# the admin panel (the exit's end) and smartdns-sync (the relay's end) when
# the admin panel sets the tunnel. The functions below are the installer's
# own, copied by tools/build-ctunnel-helper.py and held to them by
# tools/test-ctunnel.py, so a tunnel is written the same way however it is
# set. C-Tunnel is the work of CIAUB: github.com/CIAUB/C-Tunnel (AGPL-3.0).
#
#   smartdns-ctunnel kind METHOD             l4 or iface; exit 1 if unknown
#   smartdns-ctunnel needs-port METHOD DIR   exit 0 when it takes a port
#   smartdns-ctunnel userspace METHOD        exit 0 when the engine runs it
#   smartdns-ctunnel l4 SECRET               a layer-4 method's settings
#   smartdns-ctunnel iface SECRET            a network method's settings
#   smartdns-ctunnel identity SECRET FILE    a pinned method's listener identity
#   smartdns-ctunnel bridge                  the relay's nginx bridge
#
# Read from the environment: ROLE (relay or exit), RELAY_IP, EXIT_IP,
# TUNNEL_TRANSPORT, TUNNEL_DIRECTION, TUNNEL_PORT, CTUNNEL_NAME, CTUNNEL_INDEX,
# CTUNNEL_PROFILE and CTUNNEL_LIVE (the profile, and AUTO's tier now). For a
# relay's tunnel to another exit than the panel's, CTUNNEL_PAIR (what the two
# machines' small network is picked by) and CTUNNEL_BASE (the first of its
# four ports on the relay), so that it shares nothing with the main one.
set -euo pipefail
CTUNNEL_NAME="${CTUNNEL_NAME:-ddns}"
TUNNEL=ctunnel

''' + body + '''
case "${1:-}" in
    kind)
        ctunnel_transport_ok "$2" || exit 1
        if ctunnel_l4 "$2"; then echo l4; else echo iface; fi ;;
    needs-port) ctunnel_needs_port "$2" "$3" ;;
    userspace) ctunnel_userspace "$2" ;;
    l4) ctunnel_env "$2" ;;
    iface) ctunnel_iface_env "$2" ;;
    identity)
        tmp="$(mktemp -d)"
        ctunnel_quic_key "$(tunnel_token "$2")" pem > "$tmp/k.pem"
        openssl req -x509 -new -key "$tmp/k.pem" -subj /CN=localhost -days 3650 \\
            -addext "subjectAltName=DNS:localhost" -out "$tmp/c.pem" >/dev/null 2>&1
        cat "$tmp/c.pem" "$tmp/k.pem" > "$tmp/id.pem"
        install -m 600 "$tmp/id.pem" "$3"; rm -rf "$tmp" ;;
    bridge) ctunnel_bridge_text ;;
    *) sed -n '2,23p' "$0" | sed 's/^# \\{0,1\\}//'; exit 1 ;;
esac
'''
if __name__ == "__main__":
    import sys
    if "--check" in sys.argv:
        ok = io.open(OUT, encoding="utf-8").read() == helper
        print("templates/smartdns-ctunnel is " + ("current" if ok else "OUT OF DATE - run tools/build-ctunnel-helper.py"))
        sys.exit(0 if ok else 1)
    io.open(OUT, "w", encoding="utf-8", newline="\n").write(helper)
    print("wrote", OUT)
