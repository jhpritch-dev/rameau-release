import sys, importlib, os
root = sys.argv[1]
mode = sys.argv[2]  # harness | image
if mode == "harness":
    sys.path.insert(0, os.path.join(root, "harness", "router"))
else:
    sys.path.insert(0, os.path.join(root, "services", "router"))
import privacy_filter as pf
print("mode", mode, "base==builtin:", pf._BASE_PATTERNS is pf._BUILTIN_PATTERNS)

def j(*p):
    return "".join(p)

cases = [
    # false negatives (should hold)
    ("openai proj key", j("use sk-", "proj-", "Ab3dEf6hIj9kLmN0pQ2sT4vW6yZ8aB1cD3eF5gH7")),
    ("openai svcacct key", j("sk-", "svcacct-", "Ab3dEf6hIj9kLmN0pQ2sT4vW6yZ8")),
    ("github fine-grained", j("token github", "_pat_", "11ABCDEFG0abcdefghijkl_mnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUV0123")),
    ("google api key", j("key AI", "za", "SyD3x4mpl3K3yV4lu3abcdefghijklmn")),
    ("hf token", j("hf", "_", "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789")),
    ("stripe live", j("sk", "_live_", "51HabcdefghijklmnopqrstuvwxYZ")),
    ("anthropic", j("sk-", "ant-", "api03-", "abcdefghijklmnopqrstuvwxyz0123456789")),
    ("basic auth header", "Authorization: Basic dXNlcjpodW50ZXIyaHVudGVyMg=="),  # rameau-scan: allow
    ("db url with password", "postgres://admin:Hunter2Hunter2@db.prod.acme.io:5432/app"),  # rameau-scan: allow
    ("link-local ip", "the box at 169.254.10.20 answers"),  # rameau-scan: allow
    ("internal fqdn", "ssh build01.corp.acme.internal"),  # rameau-scan: allow
    ("mdns host", "ssh nas.local and copy"),  # rameau-scan: allow
    ("ipv6 ULA compressed", "peer at fd12:3456:789a::1"),
    ("ipv6 ULA full", "fd00:1:2:3:4:5:6:7"),
    ("tilde home path", "read ~/secrets/notes.txt"),
    ("root home", "cat /root/.ssh/id_rsa"),
    ("win path D drive", "open D:\\Projects\\acme-merger\\plan.docx"),
    ("win user lower", "open c:\\users\\alice\\x.py"),
    ("password in json quoted key", '{"password": "Summer2024!"}'),
    ("password with underscore unquoted", "password=my_secret_pw1"),
    ("passphrase", "passphrase: correct-horse-battery"),
    ("email at example.co", "write to bob@example.co.uk"),
    ("private ip in url", "curl http://192.168.7.20:8080/api"),  # rameau-scan: allow
    ("ip with port", "10.0.0.5:22"),  # rameau-scan: allow
    ("ip after v", "server v10.0.0.5"),
    ("ip after ==", "addr==10.0.0.5"),  # rameau-scan: allow
    ("ip >=", "host>=10.0.0.5"),  # rameau-scan: allow
    ("aws secret 40", j("aws_secret_access_key=", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")),
    ("aws secret bare", j("wJalrXUtnFEMI/K7MDENG", "/bPxRfiCYEXAMPLEKEY")),
    ("private key rsa", "-----BE" "GIN RSA PRIVATE KEY-----"),  # rameau-scan: allow
    ("pgp private", "-----BEGIN PGP PRIVATE KEY BLOCK-----"),  # rameau-scan: allow
    ("jwt", j("ey", "JhbGciOiJIUzI1NiJ9.", "eyJzdWIiOiIxMjM0In0.", "abcDEF123_-xyz")),
    ("cgnat", "peer 100.88.17.40"),  # rameau-scan: allow
    ("unc", "\\\\fileserver\\finance\\q3.xlsx"),
    ("unc forward", "//fileserver/finance/q3.xlsx"),
    # false positives (should NOT hold)
    ("fp: placeholder home", "cd /home/user/project"),  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
    ("fp: macOS Shared", "/Users/Shared/foo"),
    ("fp: example email", "mail alice@example.com"),
    ("fp: npm scope", "npm i @types/node@20.1.0"),
    ("fp: decorator email-like", "use foo@bar.baz in docs"),
    ("fp: semver 10.x", "upgrade to 10.2.3.4 build"),  # rameau-scan: allow
    ("fp: git sha 64 labelled", j("image@sha256:", "a" * 64)),
    ("fp: bare 64 hex (sha256 digest)", j("checksum ", "ab" * 32)),
    ("fp: uuid", "id 123e4567-e89b-12d3-a456-426614174000"),
    ("fp: token count", "token: 2048"),
    ("fp: token=None", "token=None"),
    ("fp: password = input()", "password = input()"),
    ("fp: password prompt", "password: Enter your password"),
    ("fp: secret word", "secret = getpass.getpass()"),
    ("fp: token = response.json()['access_token']", "token = response.json()['access_token']"),
    ("fp: token=tokenizer(text)", "token=tokenizer(text)"),
    ("fp: api_key=api_key", "api_key=api_key"),
    ("fp: password=password", "password=password"),
    ("fp: secret_key=generate()", "secret = generate_key()"),
    ("fp: ipv6 doc", "2001:db8::1"),
    ("fp: fd in code", "fd00:: is the ULA prefix"),
    ("fp: email in git log", "Author: Jane <jane@users.noreply.github.com>"),
    ("fp: /Users/me", "/Users/me/project"),  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
    ("fp: windows Users\\you", "C:\\Users\\you\\project"),
    ("fp: pwd var", "pwd = os.getcwd()"),
    ("fp: token kotlin", "val token = authService.fetchToken()"),
    ("fp: token type hint", "token: str"),
    ("fp: password: str", "password: str = Field(...)"),
    ("fp: passwordless", "token = 'abc'"),
    ("fp: hex color", "color #ff00ff"),
    ("fp: 10.0 float list", "values 10.10.10.10 are placeholders"),  # rameau-scan: allow
    ("fp: 172 subnet in docs", "docker uses 172.17.0.0/16 by default"),  # rameau-scan: allow
]
for name, text in cases:
    k = pf.private_kinds([{"role": "user", "content": text}])
    print(f"{name:45s} -> {k}")
