"""Probe the filter table rows. argv[1] = directory holding privacy_filter.py / egress_shapes.py."""
import sys, os, json
sys.path.insert(0, sys.argv[1])
for k in ("BIFROST_PRIVACY_FILTER", "BIFROST_PRIVACY_TERMS", "BIFROST_PRIVACY_EXEMPT_SOURCES"):
    os.environ.pop(k, None)
import privacy_filter as pf

def k(s, tools=None):
    return pf.private_kinds([{"role": "user", "content": s}], tools)

BS = "\\"
cases = [
    # (label, text, expect_held)
    # --- SECRET rows
    ("sk-ant", "key sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWx", True),
    ("sk-proj", "sk-proj-AbCdEfGhIjKlMnOpQrStUvWx12", True),
    ("sk legacy", "sk-AbCdEfGhIjKlMnOpQrSt", True),
    ("sk-None", "sk-None-AbCdEfGhIjKlMnOpQrStUvWx12", True),
    ("github_pat", "github_pat_11ABCDEFG0123456789abcdefghij", True),
    ("ghp", "ghp_AbCdEfGhIjKlMnOpQ" "rStUvWxYz0123456789", True),
    ("glpat", "glpat-A" "bCdEfGhIjKlMnOpQrSt", True),
    ("AIza", "AIza" + "B" * 35, True),
    ("hf", "hf_" + "a" * 34, True),
    ("stripe", "sk_live_" + "a1" * 12, True),
    ("slack", "xoxb-1234567890-abcdef", True),
    ("AKIA", "AKIAABC" "DEFGHIJKLMNOP", True),
    # --- KEYVALUE holds
    ("password=", "password=hunter22", True),
    ("DB_PASSWORD", "DB_PASSWORD=Sup3rS3cret", True),
    ("POSTGRES_PASSWORD:", "POSTGRES_PASSWORD: Sup3rS3cret", True),
    ("passphrase", "passphrase: correcthorse", True),
    ("client" "_secret", "client_" "secret=" "abc123" "def456", True),
    ("GITHUB" "_TOKEN", "GITHUB" "_TOKEN=" "abc123" "def456", True),
    ("OPENAI_" "API_KEY", "OPENAI_" "API_KEY" "=abc12" "3def456", True),
    ("AWS_SECRET", "AWS_SECRET_ACCESS_KEY=wJal" "rXUtnFEMIK7MDENGbPxRfiCY", True),
    ("api-key json", '"api-key' '": "abc123def456"', True),
    # --- KEYVALUE probes beyond the table
    ("SHORT password=admin", "password=admin", True),
    ("SHORT DB_PASSWORD=root1", "DB_PASSWORD=root1", True),
    ("camel clientSecret", 'clientS' 'ecret: "abc123def456"', True),
    ("camel accessToken", '{"accessT' 'oken": "abc123def456ghi"}', True),
    ("camel dbPassword", 'dbPassword = "Sup3rS3cret"', True),
    ("PGPASSWORD", "PGPASSWORD=Sup3rS3cret", True),
    ("MYSQL_PWD", "MYSQL_PWD=Sup3rS3cret", True),
    ("DB_PASS", "DB_PASS=Sup3rS3cret", True),
    ("php =>", "'password' => 'Sup3rS3cret'", True),
    ("cli --password", "mysql --password Sup3rS3cret", True),
    ("refres" "h_token", "refresh" "_token=" "abc123" "def456", True),
    ("x-api-key header", "x-api-k" "ey: abc123def456ghi", True),
    # --- KEYVALUE does not hold
    ("max_tokens", "max_tokens=4096", False),
    ("token_type", "token_type: bearer", False),
    ("password_policy", "password_policy: strict-mode", False),
    ("secret_name", "secret_name: my-app-secret", False),
    ("masked", "password=********", False),
    ("password=password", "password=password", False),
    ("changeme", "password=changeme", False),
    ("${X}", "password=${DB_PASSWORD}", False),
    ("{{x}}", "password={{ db_password }}", False),
    ("<your-token>", "token=<your-token>", False),
    ("os.environ", "password=os.environ['PW']", False),
    ("cfg.secret", "secret=cfg.secret", False),
    ("useToken()", "token=useToken()", False),
    ("API_KEY" " ref", "api_key=API_KEY", False),
    ("pwd path", "pwd: /var/www", False),
    # --- AUTH / BEARER / PEM / DBURL / JWT / HEX
    ("auth basic", "Authorization: Basic dXNlcjpwYXNzd29yZA==", True),  # rameau-scan: allow
    ("auth token", "Authorization: Token abcdef123456", True),  # rameau-scan: allow
    ("bare bearer", "Bearer abcdefghijklmnop1234", True),
    ("PEM rsa", "-----BE" "GIN RSA PRIVATE KEY-----\nMIIB\n-----END RSA PRIVATE KEY-----", True),  # rameau-scan: allow
    ("PEM openssh", "-----BEGIN O" "PENSSH PRIV" "ATE KEY-----\nb3Blbg==", True),  # rameau-scan: allow
    ("PEM pkcs8", "-----BE" "GIN PRIVATE KEY-----\nMIIB", True),  # rameau-scan: allow
    ("PEM enc", "-----BEGIN E" "NCRYPTED P" "RIVATE KEY-----\nMIIB", True),
    ("PEM ec", "-----BE" "GIN EC PRIVATE KEY-----\nMIIB", True),  # rameau-scan: allow
    ("PGP", "-----BEGIN PGP PRIVATE KEY BLOCK-----\nlQ", True),  # rameau-scan: allow
    ("dburl pg", "postgres://app:Sup3rS3cret@db:5432/x", True),  # rameau-scan: allow
    ("dburl redis", "redis://:Sup3rS3cret@cache:6379", True),
    ("dburl mysql", "mysql://root:pw123456@db/x", True),  # rameau-scan: allow
    ("dburl template", "postgres://app:${DB_PASSWORD}@db:5432/x", False),  # rameau-scan: allow
    ("dburl pw with slash", "postgres://app:ab/cd123@db:5432/x", True),
    ("jwt", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefABCDEF123", True),
    ("hex41", "a" * 41, True),
    ("hex64", "0123456789abcdef" * 4, True),
    ("hex40 sha", "0123456789abcdef0123456789abcdef01234567", False),
    ("sha256: digest", "sha256:" + "0123456789abcdef" * 4, False),
    ("image@sha256", "nginx@sha256:" + "0123456789abcdef" * 4, False),
    ("hex32 (undoc)", "0123456789abcdef" * 2, False),
    # --- IPs
    ("rfc1918 10", "ping 10.1.2.3", True),  # rameau-scan: allow
    ("rfc1918 192", "host 192.168.1.20", True),  # rameau-scan: allow
    ("rfc1918 172", "at 172.20.0.5", True),  # rameau-scan: allow
    ("link-local", "169.254.169.254", True),  # rameau-scan: allow
    ("cgnat", "100.100.1.2", True),  # rameau-scan: allow
    ("ula6", "fd12:3456:789a::1", True),
    ("ula6 upper", "FD12:3456:789A::1", True),
    ("ver ==", "pkg==10.1.2.3", False),  # rameau-scan: allow
    ("ver v", "v10.1.2.3", False),
    ("ula prefix", "fd00::", False),
    ("ula range", "fc00::/7", False),
    ("4part version no == (FP)", "release 10.1.2.3 is out", True),  # rameau-scan: allow
    ("ip in angle brackets", "<10.1.2.3>", True),  # rameau-scan: allow
    ("ip after >", "ping >10.1.2.3", True),  # rameau-scan: allow
    ("ip after underscore", "host_10.1.2.3", True),
    ("ip in url", "http://192.168.1.5:8080/x", True),  # rameau-scan: allow
    ("docker default", "172.17.0.2", True),  # rameau-scan: allow
    # --- INTERNALHOST
    ("nas.local", "ssh nas.local", True),  # rameau-scan: allow
    ("db.prod.internal", "db.prod.internal:5432", True),  # rameau-scan: allow
    ("x.lan", "printer.lan", True),  # rameau-scan: allow
    ("x.corp", "git.corp", True),  # rameau-scan: allow
    ("x.intranet", "wiki.intranet", True),  # rameau-scan: allow
    ("home.arpa", "router.home.arpa", True),  # rameau-scan: allow
    ("threading.local()", "x = threading.local()", False),  # rameau-scan: allow
    ("self.local", "self.local = 1", False),  # rameau-scan: allow
    ("app.internal host", "curl http://app.internal:8080/", True),  # rameau-scan: allow
    ("config.lan host", "ssh config.lan", True),  # rameau-scan: allow
    ("Host.Local.", "Connect to nas.local.", True),  # rameau-scan: allow
    # --- paths
    ("winpath", "C:" + BS + "Users" + BS + "jdoe" + BS + "x", True),
    ("winpath fwd", "c:/users/jdoe/x", True),  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
    ("winpath json-escaped", "C:" + BS*2 + "Users" + BS*2 + "jdoe" + BS*2 + "x", True),
    ("winpath Public", "C:" + BS + "Users" + BS + "Public" + BS + "x", False),
    ("nixpath home", "/home/jdoe/x", True),  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
    ("nixpath Users", "/Users/jdoe/x", True),  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
    ("nixpath user", "/home/user/x", False),  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
    ("nixpath me", "/home/me/x", False),  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
    ("unc", BS*2 + "fileserver" + BS + "finance" + BS + "q3.xlsx", True),
    ("unc json-escaped", BS*4 + "fileserver" + BS*2 + "finance", True),
    ("miss ~/", "~/notes/x.md", False),
    ("miss /root", "/root/x", False),
    ("miss D:", "D:" + BS + "Projects" + BS + "x", False),
    ("miss identifier", "DB_PASSWORD=my_pass_1", False),
    ("ci runner FP", "/home/runner/work/x", True),  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
    # --- EMAIL
    ("email", "mail jdoe@acme.io", True),
    ("email example.com", "a@example.com", False),
    ("email .test", "a@foo.test", False),
    ("email noreply", "1+x@users.noreply.github.com", False),
    ("git@ scp", "git@github.com:org/repo.git", False),
    ("foo@bar.baz FP", "foo@bar.baz", True),
]

bad = []
for label, text, expect in cases:
    got = k(text)
    held = bool(got)
    flag = "OK " if held == expect else "MISMATCH"
    if held != expect:
        bad.append(label)
    print(f"{flag} {label!r:32} expect_held={expect!s:5} got={got}")
# structural probes
print("--- structural")
print("non-dict msg", pf.private_kinds(["hi"]))
print("dict content", pf.private_kinds([{"role": "user", "content": {"x": "10.1.2.3"}}]))  # rameau-scan: allow
print("tool args obj", pf.private_kinds([{"role": "assistant", "tool_calls": [{"function": {"arguments": {"a": "10.1.2.3"}}}]}]))  # rameau-scan: allow
print("tools def", pf.private_kinds([{"role": "user", "content": "hi"}], tools=[{"function": {"description": "nas.local"}}]))  # rameau-scan: allow
print("bytes value", pf.private_kinds([{"role": "user", "content": b"10.1.2.3"}]))  # rameau-scan: allow
print("int key dict", pf.private_kinds([{"role": "user", "content": {1: "x"}}]))
print("directive", [pf.directive(v) for v in (None, "", "cloud", " CLOUD ", "Local", "local, cloud", "local-only", "clouds")])
os.environ["BIFROST_PRIVACY_TERMS"] = "zeta-host,Proj X"
print("TERM", k("ssh ZETA-HOST now"), k("zeta-hosts"), k("proj x"), k("zeta-host_backup"))
print("MISMATCHES:", bad)
