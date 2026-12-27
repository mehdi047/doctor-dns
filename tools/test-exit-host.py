#!/usr/bin/env python3
"""The exit's plain HTTP goes only to the names it is for.

nginx picks the server by the name in the request line when there is one, and
leaves the Host header as it came. With the destination built from the header,
"GET http://a.playstation.net/" beside "Host: 127.0.0.1:19999" had the exit
connect to any site and port, its own loopback included. And a pattern that
took any character let "example.com?.playstation.net" through, which in an
address is example.com. Reported privately, and reproduced on nginx 1.24.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label + ("" if cond else " - %s" % (detail,)))
    if not cond:
        fails.append(label)


with open(os.path.join(HERE, "..", "templates", "exit-nginx.conf"), encoding="utf-8") as fh:
    lines = [l.strip() for l in fh if not l.strip().startswith("#")]

print("where a request goes is the name that was matched")
check("no address and no header is built from the Host header as sent",
      not [l for l in lines if "$http_host" in l and not l.startswith("map $http_host $blizzard_port")],
      [l for l in lines if "$http_host" in l])
check("the console block goes to port 80 of $host",
      "proxy_pass http://$plain_out$request_uri;" in lines and "default  $host:80;" in lines
      and "map $host $plain_out {" in lines)
check("Battle.net's to 1119 of it", "proxy_pass http://$patch_out$request_uri;" in lines
      and "default  $host:1119;" in lines and "map $host $patch_out {" in lines)
check("its port is passed on as the launcher wrote it, and only that one",
      "proxy_set_header Host $host$blizzard_port;" in lines and '~:1119$  ":1119";' in lines)

print("and only a plain name is matched")
found = [re.match(r"server_name ~(\S+);$", l) for l in lines]
consoles, blizzard = [re.compile(m.group(1)) for m in found if m]
for rx, good, bad in (
        (consoles, ("gst.prod.dl.playstation.net", "assets1.xboxlive.com", "cdn.callofduty.com",
                    "cod-assets.cdn.callofduty.com", "dl.delivery.mp.microsoft.com",
                    "level3.blizzard.com", "a_b-c.playstation.com", "ctest.cdn.nintendo.net",
                    "conntest.nintendowifi.net"), ".playstation.net"),
        (blizzard, ("eu.patch.battle.net", "level3.blizzard.com"), ".battle.net")):
    check("the real names still are", all(rx.search(g) for g in good),
          [g for g in good if not rx.search(g)])
    odd = [c for c in "?#/\\@:%&;$ \t\"'[]{}|" if rx.search("example.com" + c + bad)]
    check("  nothing that would end the name in an address is", not odd, odd)
    check("  nor another site, or one that only starts like it",
          not any(rx.search(x) for x in ("example.com", bad[1:] + ".example.com", "127.0.0.1")))

print()
if fails:
    print("%d FAILED: %s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("all checks passed")
