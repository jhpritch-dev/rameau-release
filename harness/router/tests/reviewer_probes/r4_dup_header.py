"""Duplicate X-Bifrost-Egress header fields: what does the router read? argv[1] = harness/router dir."""
import sys
sys.path.insert(0, sys.argv[1])
from starlette.datastructures import Headers
import privacy_filter as pf
for raw in ([(b"x-bifrost-egress", b"cloud"), (b"x-bifrost-egress", b"local")],
            [(b"x-bifrost-egress", b"local"), (b"x-bifrost-egress", b"cloud")],
            [(b"x-bifrost-egress", b"cloud, local")]):
    h = Headers(raw=raw)
    v = h.get("X-Bifrost-Egress")
    print([x[1].decode() for x in raw], "-> get():", repr(v), "getlist():", h.getlist("X-Bifrost-Egress"),
          "decision on clean prompt:", pf.egress_decision([{"role": "user", "content": "hello"}], "", v))
