import sys, os
sys.path.insert(0, sys.argv[1])
import privacy_filter as pf
import egress_guard  # harness only; services has no egress_guard -> guarded below
for t in ["<host>10.0.0.5</host>", "<server>nas.internal</server>", "<add key=\"Password\" value=\"Hunter22x\"/>",  # rameau-scan: allow
          "apiToken: 'Zq8Zq8Zq8Zq8'", "openaiApiKey=Zq8Zq8Zq8Zq8", "MYSQL_ROOT_PASSWORD=pw", "pin=1234",
          "$env:DB_PASSWORD = 'Zq8Zq8Zq8Zq8'", "set PASSWORD=Zq8Zq8Zq8Zq8", "password: my dog"]:
    print(repr(t), pf.private_kinds([{"role": "user", "content": t}]))
