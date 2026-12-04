import sys, os, importlib
tree = sys.argv[1]
sys.path.insert(0, tree)
os.environ.pop("BIFROST_PRIVACY_TERMS", None)
import privacy_filter as pf
try:
    import egress_guard as eg
except Exception as e:
    eg = None

def k(text):
    return pf.private_kinds([{"role": "user", "content": text}])

def ck(text):
    return pf.credential_kinds([{"role": "user", "content": text}])

def mask(text):
    if eg is None:
        return "(no mask)"
    out, m = eg.sanitize_outbound(text, kinds=eg._SECRET_KINDS)
    return out

AK = "AKIA" + "QWERTYUIOPASDFGH"
SKA = "sk-ant-" + "api03-" + "abcdefghijklmnopqrstuvwxyz012345"
GHP = "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789"
PW = "Tr0ub4dor" + "Zq9"

HOLD = {
 # SECRET
 "sk-ant": f"key {SKA}",
 "sk-proj": "sk-proj-" + "a" * 10 + "B" * 12,
 "sk-None": "sk-None-" + "abcDEF123456" * 2,
 "legacy sk": "sk-" + "abcdEFGH12345678wxyz",
 "github_pat": "github_pat_" + "11ABCDEFG0" * 3,
 "ghp": GHP,
 "glpat": "glpat-" + "abcdefghij" * 2,
 "AIza": "AIza" + "SyA1234567890abcdefghijklmnopqrstuv",
 "hf_": "hf_" + "abcdefghij" * 3 + "XY",
 "stripe": "sk_live_" + "abcdefghijklmnop1234",
 "rk_live": "rk_live_" + "abcdefghijklmnop1234",
 "slack": "xoxb-" + "1234567890-abcdef",
 "AKIA": AK,
 "ASIA": "ASIA" + "QWERTYUIOPASDFGH",
 # KEYVALUE rows
 "password=": f"password={PW}",
 "DB_PASSWORD": f"DB_PASSWORD={PW}",
 "DB_PASS": f"DB_PASS={PW}",
 "MYSQL_PWD": f"MYSQL_PWD={PW}",
 "POSTGRES_PASSWORD:": f"POSTGRES_PASSWORD: {PW}",
 "passphrase": "passphrase: correct horse battery staple",
 "client_secret": f"client_secret={PW}",
 "GITHUB_TOKEN": f"GITHUB_TOKEN={PW}",
 "OPENAI_API_KEY": f"OPENAI_API_KEY={PW}",
 "AWS_SECRET_ACCESS_KEY": f"AWS_SECRET_ACCESS_KEY={PW}",
 '"api-key": "..."': f'{{"api-key": "{PW}"}}',
 "clientSecret": f"clientSecret={PW}",
 "accessToken": f"accessToken: \"{PW}\"",
 "dbPassword": f"dbPassword={PW}",
 "apiToken": f"apiToken={PW}",
 "openaiApiKey": f"openaiApiKey={PW}",
 "PGPASSWORD": f"PGPASSWORD={PW}",
 "apikey": f"apikey={PW}",
 "php =>": f"'password' => '{PW}'",
 "--password X": f"mysql --password {PW}",
 "--token=X": f"tool --token={PW}",
 '--api-key "X"': f'tool --api-key "{PW}"',
 "password=admin": "password=admin",
 "MYSQL_ROOT_PASSWORD=pw": "MYSQL_ROOT_PASSWORD=pw",
 "password=1234": "password=1234",
 # AUTH
 "Authorization Basic": "Authorization: Basic dXNlcjpwYXNzd29yZA==",  # rameau-scan: allow
 "Authorization Bearer": "Authorization: Bearer abcdefgh12345678",  # rameau-scan: allow
 "Authorization Token": "Authorization: Token abcdefgh12345678",  # rameau-scan: allow
 "bare Bearer": "use Bearer abcdefghijklmnop1234",
 # PEM
 "PEM RSA": "-----BE" "GIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----",  # rameau-scan: allow
 "PEM OPENSSH": "-----BEGIN " "OPENSSH PR" "IVATE KEY-----\nabc",  # rameau-scan: allow
 "PEM PKCS8": "-----BE" "GIN PRIVATE KEY-----\nabc",  # rameau-scan: allow
 "PEM ENCRYPTED": "-----BEGIN E" "NCRYPTED P" "RIVATE KEY-----\nabc",
 "PGP": "-----BE" "GIN PGP PRIVATE KEY BLOCK-----\nabc",  # rameau-scan: allow
 "PEM EC": "-----BEGIN EC PRIVATE KEY-----\nabc",  # rameau-scan: allow
 # DBURL
 "dburl": f"postgres://app:{PW}@db.example.com:5432/x",  # rameau-scan: allow
 "redis url": f"redis://:{PW}@cache.example.com:6379",
 # JWT / HEX
 "JWT": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcDEF123",
 "hex41": "a" * 20 + "0123456789abcdef01234",
 # IP
 "privip": "box at 192.168.7.20 is down",  # rameau-scan: allow
 "link-local": "169.254.10.20",  # rameau-scan: allow
 "cgnat": "peer 100.101.2.3",  # rameau-scan: allow
 "ula6": "fd12:3456:789a::1",
 "tag ip": "<host>10.0.0.5</host>",  # rameau-scan: allow
 "angle ip": "<10.1.2.3>",  # rameau-scan: allow
 "redirect ip": "ping >10.1.2.3",  # rameau-scan: allow
 "underscore ip": "host_10.1.2.3",
 # host
 "app.internal url": "http://app.internal/x",  # rameau-scan: allow
 "ssh corp": "ssh build.corp",  # rameau-scan: allow
 "prose lan": "the printer is nas.lan now",  # rameau-scan: allow
 "home.arpa": "router.home.arpa",  # rameau-scan: allow
 "config.local prose": "connect to config.local please",  # rameau-scan: allow
 # paths
 "winpath": r"C:\Users\alice\x",  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
 "winpath fwd": "c:/users/alice/x",  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
 "winpath doubled": "C:\\\\Users\\\\alice\\\\x",
 "nix": "/home/alice/src",  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
 "mac": "/Users/alice/src",  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
 "unc": r"\\fileserver\finance\q.xlsx",
 "unc doubled": "\\\\\\\\fileserver\\\\finance",
 "email": "mail bob@acme-corp.com",
}
PASS = {
 "max_tokens": "max_tokens=4096", "max_token": "max_token=4096", "token_type": "token_type: bearer",
 "password_policy": "password_policy: strict", "secret_name": "secret_name: db-creds", "bypass": "bypass=1",
 "prose pw": "password: my dog", "required": "Password: required", "inherit": "secrets: inherit",
 "token=42": "token=42", "masked": "password=********", "pw=pw": "password=password", "changeme": "password=changeme",
 "your_password_here": "password=your_password_here", "${X}": "password=${DB_PASSWORD}", "{{x}}": "password={{ pw }}",
 "<your-token>": "token=<your-token>", "os.environ": "password = os.environ['PW']", "cfg.secret": "secret = cfg.secret",
 "useToken()": "token = useToken()", "API_KEY ref": "api_key = API_KEY", "password == x": "if password == x:", "pwd path": "pwd: /var/www",
 "-p short": "mysql -p secretpw", "40hex sha": "a" * 40, "sha256 digest": "sha256:" + "a" * 64,
 "version ==": "pip install pkg==10.2.3.4", "version pkg<": "pkg<10.1.2.3", "v version": "v10.1.2.3",  # rameau-scan: allow
 "ula prefix": "fd00::/8", "x = app.internal": "x = app.internal", "foo(config.local)": "foo(config.local)",  # rameau-scan: allow
 "user path": "/home/user/.bashrc", "runner": "/home/runner/work", "Public": r"C:\Users\Public\Desktop",  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
 "example email": "a@example.com", "noreply": "1+x@users.noreply.github.com", "git@": "git@github.com:org/repo.git",
 "ssh://git@": "ssh://git@github.com/org/repo",
 "tilde": "~/notes/x", "root": "/root/x", "D:": r"D:\Projects\acme",
}
ORDINARY = [
 "How do I set the token limit for the API? max_tokens should be 2048.",
 "def login(user, password):\n    return auth.check(user, password)",
 "export PATH=$PATH:/usr/local/bin",
 "The password field must be at least 8 characters.",
 "git commit -m 'fix token refresh'",
 "curl -H 'Content-Type: application/json' https://api.github.com/repos/x/y",
 "const token = await getToken();",
 "password: str = Field(..., min_length=8)",
 "self.token = token",
 "token: Optional[str] = None",
 "password = request.form['password']",
 "SECRET_KEY = os.getenv('SECRET_KEY')",
 "if not token: raise ValueError('missing token')",
 "auth_token: ${{ secrets.GITHUB_TOKEN }}",
 "docker run -e POSTGRES_PASSWORD=$POSTGRES_PASSWORD postgres",
 "localStorage.setItem('token', token)",
 "headers = {'Authorization': f'Bearer {token}'}",
 "The secret: keep functions small.",
 "resetToken: string;",
 "csrf_token = generate_csrf()",
 "pagination: nextPageToken: string",
 "Use kubectl get pods -n kube-system",
 "server listening on 0.0.0.0:8080",
 "ls ~/projects && cd ~/projects/app",
 "In React, use useState and useEffect.",
 "access_token = response.json()['access_token']",
 "password=hunter2 is a famous example",
 "token=abc123",
 "api_key: sk-xxxxxxxx",
 "id_token: <jwt>",
 "passwd: x",
 "\"password\": \"\",",
 "Password: ",
 "token: string",
 "password = getpass.getpass()",
 "AUTH_TOKEN=\"$(cat /run/secrets/token)\"",
 "secret_key_base: <%= ENV['SECRET_KEY_BASE'] %>",
 "The lan party is at mike.local tonight",  # rameau-scan: allow
 "import threading; threading.local()",  # rameau-scan: allow
 "spring.datasource.password=${DB_PASS}",
 "token = jwt.encode(payload, key)",
 "passwordless login with magic links",
 "client_secret: 'YOUR_CLIENT_SECRET'",
 "password: hunter2",
 "my token is: abcdef",
 "pass: true",
]
def fmt(lst): return ",".join(lst) if lst else "-"
print("=== HOLD rows (expect kinds) ===")
for name, t in HOLD.items():
    kk = k(t)
    line = f"{'OK  ' if kk else 'MISS'} {name:28s} kinds={fmt(kk)}"
    if eg is not None and any(x in ("SECRET","KEYVALUE","AUTHHEADER","BEARER","PEM","DBURL","JWT","HEXSECRET") for x in kk):
        mm = mask(t)
        line += f"  masked={'Y' if mm != t else 'N'} residual={fmt(eg.outbound_leak_report([{'role':'user','content':mm}], {})['residual'].keys())}"
    print(line)
print("=== PASS rows (expect none) ===")
for name, t in PASS.items():
    kk = k(t)
    print(f"{'OK  ' if not kk else 'FP  '} {name:28s} kinds={fmt(kk)}")
print("=== ORDINARY developer text ===")
n = 0
for t in ORDINARY:
    kk = k(t)
    if kk: n += 1
    print(f"{'HOLD' if kk else 'pass'} kinds={fmt(kk):20s} {t!r}")
print(f"ordinary held: {n}/{len(ORDINARY)}")
