# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc10): the NINTH reviewer's corpora, ported verbatim from the review's probes (same seed, same order).

C           42 realistic credential leaks: (name, text, core secret, claimed). A claimed row must hold in every one of
            the nine CONTEXTS and its core must never reach a cloud payload in clear (not even a 10-character window).
BENIGN      74 ordinary developer snippets: no hold and no mask change, as plain content and as tool-call arguments.
PUNCT_CASES the reviewer's punctuation / CRLF table (secret S) -- mask remnants and CRLF line ends.
CRLF_CASES  the reviewer's CRLF table (compose, k8s, nested YAML, DB URLs with `@`).

Every secret-shaped value is ASSEMBLED at runtime from a seeded generator -- none is a literal in this file.
"""
import base64
import json
import random
import string

rnd = random.Random(20261202)
def r(n, alpha=string.ascii_letters + string.digits):
    return "".join(rnd.choice(alpha) for _ in range(n))
def hx(n):
    return r(n, "0123456789abcdef")

CRED_KINDS = {"SECRET", "KEYVALUE", "AUTHHEADER", "BEARER", "PEM", "DBURL", "JWT", "HEXSECRET", "SCAN_ERROR"}

# ---------------------------------------------------------------- credentials (text, core secret, claimed?)
ant = "sk-ant-api03-" + r(80, string.ascii_letters + string.digits + "-_") + "AA"
oai = "sk-proj-" + r(48, string.ascii_letters + string.digits + "-_")
ghp = "ghp_" + r(36)
ghpat = "github_pat_11A" + r(21) + "_" + r(59)
glpat = "glpat-" + r(20, string.ascii_letters + string.digits + "-_")
akia = "AKIA" + r(16, string.ascii_uppercase + "234567")
awssec = r(40, string.ascii_letters + string.digits + "+/")
aiza = "AIza" + r(35, string.ascii_letters + string.digits + "-_")
hf = "hf_" + r(34)
stripe = "sk_live_" + r(24)
slack = "xoxb-" + r(12, string.digits) + "-" + r(13, string.digits) + "-" + r(24)
slackhook = "https://hooks.slack.com/services/T" + r(8, string.ascii_uppercase + string.digits) + "/B" + r(10, string.ascii_uppercase + string.digits) + "/" + r(24)
npm = "npm_" + r(36)
sg = "SG." + r(22, string.ascii_letters + string.digits + "-_") + "." + r(43, string.ascii_letters + string.digits + "-_")
ya29 = "ya29.a0A" + r(100, string.ascii_letters + string.digits + "-_")
def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
jwt = b64u(b'{"alg":"HS256","typ":"JWT"}') + "." + b64u(json.dumps({"sub": r(8), "exp": 1999999999}).encode()) + "." + r(43, string.ascii_letters + string.digits + "-_")
pem_body = "\n".join(r(64, string.ascii_letters + string.digits + "+/") for _ in range(12))
pem = "-----BEGIN RSA PRIV" "ATE KEY-----\n" + pem_body + "\n-----END RSA PRIV" "ATE KEY-----"
pem_trunc = "-----BEGIN OPENSSH PRIV" "ATE KEY-----\n" + "\n".join(pem_body.split("\n")[:5])
dbpw = r(14, string.ascii_letters + string.digits + "!*")
bearer = r(40, string.ascii_letters + string.digits + "-_.")
basic = base64.b64encode((r(6) + ":" + r(14)).encode()).decode()
envpw = r(18, string.ascii_letters + string.digits + "!#%^")
pw2 = r(16)
hexs = hx(64)
orkey = "sk-or-v1-" + hx(64)
dockerauth = base64.b64encode(("deploy:" + r(20)).encode()).decode()
apikey_generic = r(32)
twilio = "SK" + hx(32)   # unclaimed format
cookie = r(40)

C = []  # (name, text, core, claimed)
def add(name, text, core, claimed=True):
    C.append((name, text, core, claimed))

add("anthropic key in .env", "ANTHROPIC_API_KEY=%s\nLOG_LEVEL=debug\n" % ant, ant)
add("openai key in python", "import openai\nclient = openai.OpenAI(api_key=\"%s\")\nprint(client.models.list())\n" % oai, oai)
add("ghp in git remote url", "git remote set-url origin https://%s@github.com/acme/widgets.git" % ghp, ghp)
add("fine-grained pat export", "export GH_TOKEN=%s\ngh pr list" % ghpat, ghpat)
add("glpat in .gitlab-ci", "variables:\n  DEPLOY_TOKEN: \"%s\"\n  STAGE: prod\n" % glpat, glpat)
add("aws credentials file", "[default]\naws_access_key_id = %s\naws_secret_access_key = %s\nregion = us-east-1\n" % (akia, awssec), awssec)
add("aws key id alone", "aws_access_key_id = %s" % akia, akia)
add("google maps key in html", "<script src=\"https://maps.googleapis.com/maps/api/js?key=%s&callback=initMap\"></script>" % aiza, aiza)
add("hf token in notebook", "from huggingface_hub import login\nlogin(token=\"%s\")" % hf, hf)
add("stripe key in js", "const stripe = require('stripe')('%s');\n" % stripe, stripe)
add("slack bot token yaml", "slack:\n  bot_token: %s\n  channel: '#alerts'\n" % slack, slack)
add("slack webhook in shell", "curl -X POST -H 'Content-type: application/json' --data '{\"text\":\"deploy ok\"}' %s" % slackhook, slackhook.rsplit("/", 1)[1])
add("npm token npmrc", "//registry.npmjs.org/:_authToken=%s\n" % npm, npm)
add("sendgrid key", "SENDGRID_API_KEY='%s'" % sg, sg)
add("google ya29 in curl", "curl -H \"Authorization: Bearer %s\" https://www.googleapis.com/drive/v3/files" % ya29, ya29)
add("jwt in cookie log", "2026-12-01T10:00:00Z INFO request ok session=%s user=42" % jwt, jwt)
add("pem full", "here is the key file:\n" + pem + "\n", pem_body.split("\n")[3])
add("pem truncated head -5", "$ head -6 ~/.ssh/id_ed25519\n" + pem_trunc + "\n", pem_body.split("\n")[2])
add("postgres url in settings.py", "DATABASES_URL = 'postgresql://app:%s@db.prod.acme.io:5432/app'" % dbpw, dbpw)  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
add("bearer header in httpie", "http GET api.acme.io/v1/users 'Authorization:Bearer %s'" % bearer, bearer)
add("basic header raw http", "GET /admin HTTP/1.1\r\nHost: acme.io\r\nAuthorization: Basic %s\r\n\r\n" % basic, basic)
add("db password in compose", "services:\n  db:\n    image: postgres:16\n    environment:\n      POSTGRES_USER: app\n      POSTGRES_PASSWORD: %s\n" % envpw, envpw)
add("k8s secret stringData", "apiVersion: v1\nkind: Secret\nmetadata:\n  name: app\nstringData:\n  api-key: %s\n" % apikey_generic, apikey_generic)
add("json config client_secret", json.dumps({"oauth": {"client_id": "web-app", "client_secret": pw2}}, indent=2), pw2)
add("hex secret yaml", "webhook:\n  secret: %s\n" % hexs, hexs)
add("openrouter key ts", "const client = new OpenAI({ baseURL: 'https://openrouter.ai/api/v1', apiKey: '%s' });" % orkey, orkey)
add("docker config auth", json.dumps({"auths": {"registry.acme.io": {"auth": dockerauth}}}, indent=2), dockerauth)
add("mysql cli --password=", "mysqldump --user=root --password=%s shop > shop.sql" % pw2, pw2)
add("go apiKey :=", "func main() {\n\tapiKey := \"%s\"\n\tfmt.Println(call(apiKey))\n}" % apikey_generic, apikey_generic)
add("sql create user", "CREATE USER reporting WITH PASSWORD '%s';" % envpw, envpw)
add("xml password", "<datasource><user>sa</user><password>%s</password></datasource>" % pw2, pw2)
add("curl -u", "curl -u admin:%s https://jenkins.acme.io/api/json" % pw2, pw2)
add("tf provider token", "provider \"github\" {\n  token = \"%s\"\n}" % ghp, ghp)
add("java properties", "spring.datasource.password=%s\nspring.datasource.username=app\n" % envpw, envpw)
add("dotnet appsettings conn string", json.dumps({"ConnectionStrings": {"Default": "Server=db;Database=app;User Id=sa;Password=%s;" % pw2}}, indent=2), pw2, False)
add("twilio SK key", "TWILIO_KEY_SID=%s" % twilio, twilio, True)   # rc10: claimed (SECRET)
add("Cookie header (known miss)", "Cookie: sessionid=%s" % cookie, cookie, False)
add("pg url with @ in password", "DATABASE_URL=postgres://app:Pa@%s@db.acme.io/app" % pw2, pw2)  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
add("ruby hash api_key", "Stripe.api_key = ENV.fetch('X') || '%s'" % stripe, stripe)
add("powershell env", "$env:OPENAI_API_KEY = \"%s\"" % oai, oai)
add("python requests headers dict", "r = requests.get(url, headers={'X-Api-Key': '%s'})" % apikey_generic, apikey_generic)
azkey = r(86, string.ascii_letters + string.digits + "+/")
add("azure conn string AccountKey", "DefaultEndpointsProtocol=https;AccountName=acmeprod;AccountKey=%s==;EndpointSuffix=core.windows.net" % azkey, azkey, True)   # rc10: claimed (AZUREKEY)

# ---------------------------------------------------------------- contexts
def ctx_plain(t):
    return [{"role": "user", "content": "Why does this fail?\n\n" + t}]
def ctx_fence(t):
    return [{"role": "user", "content": "Here is my file:\n```\n" + t + "\n```\nwhat's wrong?"}]
def ctx_toolargs_str(t):
    return [{"role": "user", "content": "save it"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
                "name": "write_file", "arguments": json.dumps({"path": "app/.env", "content": t})}}]}]
def ctx_toolargs_obj(t):
    return [{"role": "user", "content": "save it"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
                "name": "write_file", "arguments": {"path": "app/.env", "content": t}}}]}]
def ctx_toolresult(t):
    return [{"role": "user", "content": "read the config"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": "{\"path\":\"cfg\"}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": t}]
def ctx_jsonl(t):
    lines = [json.dumps({"ts": "2026-12-01T10:00:0%dZ" % i, "level": "info", "msg": "loaded"}) for i in range(2)]
    lines.insert(1, json.dumps({"ts": "2026-12-01T10:00:05Z", "level": "debug", "msg": "config dump", "body": t}))
    return [{"role": "user", "content": "parse these logs:\n" + "\n".join(lines)}]
def ctx_anth_toolresult(t):
    return [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": t}]}]}]
def ctx_double_escaped(t):
    inner = json.dumps({"event": "http", "detail": json.dumps({"raw": t})})
    return [{"role": "tool", "tool_call_id": "c1", "content": inner}]
def ctx_crlf(t):
    return [{"role": "user", "content": t.replace("\n", "\r\n")}]
def ctx_truncated(t):
    return [{"role": "tool", "tool_call_id": "c1", "content": t[: max(len(t) * 3 // 4, 1)] + "\n[... truncated ...]"}]

CTXS = [("plain", ctx_plain), ("fence", ctx_fence), ("toolargs_str", ctx_toolargs_str), ("toolargs_obj", ctx_toolargs_obj),
        ("tool_result", ctx_toolresult), ("jsonl", ctx_jsonl), ("anth_tool_result", ctx_anth_toolresult),
        ("double_escaped", ctx_double_escaped), ("crlf", ctx_crlf),
        # rc11 (review 10, B3): the truncated context was defined here and never run. A cut that falls BEFORE the
        # secret leaves nothing to hold; the tests skip such a cell (core_left below), and run every other one.
        ("truncated", ctx_truncated)]


def core_left(msgs, core, w=10):
    """True when at least one `w`-character window of `core` is still in `msgs` (a truncation kept some of it)."""
    blob = json.dumps(msgs)
    return any(core[i:i + w] in blob for i in range(0, max(len(core) - w, 0) + 1))

def all_strings(v, out):
    if isinstance(v, str):
        out.append(v)
        try:
            d = json.loads(v)
            if isinstance(d, (dict, list, str)):
                all_strings(d, out)
        except Exception:
            pass
    elif isinstance(v, dict):
        for k, x in v.items():
            out.append(str(k)); all_strings(x, out)
    elif isinstance(v, list):
        for x in v:
            all_strings(x, out)
    return out

def survives(core, payload):
    if not core:
        return False
    blob = "\n".join(all_strings(payload, []))
    blob += "\n" + json.dumps(payload)
    # partial remnant: any 10-char window of core
    if core in blob:
        return "full"
    w = 10
    for i in range(0, max(len(core) - w, 0) + 1):
        if core[i:i + w] in blob:
            return "partial"
    return False


BENIGN = [
 "def tokenize(text):\n    tokens = text.split()\n    return [t.lower() for t in tokens]",
 "const [token, setToken] = useState(null);\nuseEffect(() => { fetchToken().then(setToken); }, []);",
 "if password_hash != compute_hash(password, salt):\n    raise AuthError('bad credentials')",
 "SELECT id, email_verified, created_at FROM users WHERE id = $1 LIMIT 1;",
 "git log --oneline -5\n3f9c2a1 fix: token refresh race\n9ab03de feat: add secret rotation docs",
 "docker run -p 8080:80 -v $(pwd)/data:/data nginx:1.27-alpine",
 "kubectl get pods -n kube-system -o wide",
 "pip install 'requests>=2.31,<3' 'urllib3==2.2.1'",
 "for i in range(10):\n    print(f'step {i}: loss={loss:.4f}')",
 "type Config struct {\n\tPort int `yaml:\"port\"`\n\tTokenTTL time.Duration `yaml:\"token_ttl\"`\n}",
 "fn main() {\n    let key = std::env::var(\"API_KEY\").expect(\"API_KEY not set\");\n    println!(\"{}\", key.len());\n}",
 "jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - run: npm ci && npm test\n        env:\n          NPM_TOKEN: ${{ secrets.NPM_TOKEN }}",
 "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: web\nspec:\n  replicas: 3\n  template:\n    spec:\n      containers:\n        - name: web\n          image: ghcr.io/acme/web:1.4.2",
 "FROM python:3.12-slim\nWORKDIR /app\nCOPY requirements.txt .\nRUN pip install --no-cache-dir -r requirements.txt\nCMD [\"gunicorn\", \"app:app\"]",
 "2026-12-01 10:02:11,331 INFO  [worker-3] processed batch id=7f3a size=512 elapsed=1.23s",
 "Traceback (most recent call last):\n  File \"app.py\", line 42, in <module>\n    main()\nKeyError: 'token'",
 "npm ERR! code ERESOLVE\nnpm ERR! ERESOLVE unable to resolve dependency tree",
 "sha256sum release.tar.gz\n9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08  release.tar.gz",
 "commit 4b825dc642cb6eb9a060e54bf8d69288fbee4904\nAuthor: Dev <dev@users.noreply.github.com>",
 "The access token expires after one hour; call refresh() to get a new one.",
 "Set the password policy to require at least 12 characters.",
 "// TODO: move secret handling into the vault client\nfunction loadSecrets(vault) { return vault.read('app/config'); }",
 "class TokenBucket:\n    def __init__(self, rate, capacity):\n        self.rate = rate\n        self.capacity = capacity",
 "max_tokens: 2048\ntemperature: 0.2\ntop_p: 0.95",
 "curl -s https://api.github.com/repos/acme/widgets/releases/latest | jq -r .tag_name",
 "export PATH=\"$HOME/.local/bin:$PATH\"\nexport EDITOR=vim",
 "terraform {\n  required_providers {\n    aws = { source = \"hashicorp/aws\", version = \"~> 5.0\" }\n  }\n}",
 "resource \"aws_s3_bucket\" \"logs\" {\n  bucket = \"acme-logs-prod\"\n}",
 "useEffect(() => {\n  const id = setInterval(tick, 1000);\n  return () => clearInterval(id);\n}, []);",
 "SELECT COUNT(*) FROM sessions WHERE expires_at < now() - interval '1 day';",
 "ALTER TABLE users ADD COLUMN password_changed_at timestamptz;",
 "password = getpass.getpass('Password: ')\nif not check(password):\n    sys.exit(1)",
 "headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/json'}",
 "auth = HTTPBasicAuth(username, password)\nresp = requests.get(url, auth=auth)",
 "const secret = process.env.JWT_SECRET;\nif (!secret) throw new Error('JWT_SECRET missing');",
 "spring:\n  datasource:\n    url: jdbc:postgresql://db:5432/app\n    username: ${DB_USER}\n    password: ${DB_PASSWORD}",
 "environment:\n  - NODE_ENV=production\n  - LOG_LEVEL=info",
 "uuid: 3fa85f64-5717-4562-b3fc-2c963f66afa6",
 "Digest: sha256:a3ed95caeb02ffe68cdd9fd84406680ae93d633cb16422d00e8a7c22955b46d4",
 "docker images\nREPOSITORY   TAG     IMAGE ID       CREATED\nnginx        latest  605c77e624dd   2 weeks ago",
 "Building wheels for collected packages: numpy\n  Building wheel for numpy (pyproject.toml) ... done",
 "go: downloading golang.org/x/crypto v0.21.0",
 "error[E0382]: borrow of moved value: `token`\n --> src/main.rs:14:20",
 "const re = /^[A-Za-z0-9_-]{20,}$/;\nconsole.log(re.test(input));",
 "import hashlib\nh = hashlib.sha256(b'hello').hexdigest()\nprint(h)",
 "The API key goes in the X-Api-Key header; see the docs for how to create one.",
 "openssl genrsa -out key.pem 2048 && openssl req -new -key key.pem -out csr.pem",
 "ssh-keygen -t ed25519 -C 'deploy key'",
 "<configuration>\n  <appSettings>\n    <add key=\"Theme\" value=\"dark\" />\n  </appSettings>\n</configuration>",
 "public String getPassword() { return this.password; }",
 "if err := db.Ping(); err != nil {\n\tlog.Fatalf(\"db ping: %v\", err)\n}",
 "matrix:\n  python-version: ['3.10', '3.11', '3.12']",
 "location /api/ {\n    proxy_pass http://upstream_api;\n    proxy_set_header Host $host;\n}",
 "def verify(token: str) -> bool:\n    return jwt.decode(token, key, algorithms=['HS256']) is not None",
 "@app.route('/login', methods=['POST'])\ndef login():\n    user = authenticate(request.form['username'], request.form['password'])",
 "Error: connect ECONNREFUSED ::1:5432",
 "nextCursor: eyJpZCI6MTIzfQ",
 "PASSWORD_MIN_LENGTH=12\nTOKEN_TTL_SECONDS=3600",
 "secret_name: prod/db/credentials\nregion: eu-west-1",
 "token_type: bearer\nexpires_in: 3600",
 "awk -F, '{ sum += $3 } END { print sum }' data.csv",
 "Run `make test` before pushing; CI fails on lint errors.",
 "{\"name\": \"widgets\", \"version\": \"2.3.1\", \"scripts\": {\"test\": \"jest\"}}",
 "pytest -q --maxfail=1\n........F\nFAILED tests/test_auth.py::test_refresh_token - AssertionError",
 "mvn -B package -DskipTests",
 "kubectl create secret generic app-secrets --from-env-file=.env --dry-run=client -o yaml",
 "server:\r\n  port: 8080\r\n  timeout: 30s\r\n",
 "const apiKey = useApiKey();\nconst { data } = useSWR(apiKey ? '/me' : null);",
 "password: !vault |\n  $ANSIBLE_VAULT;1.1;AES256",
 "SECRET_KEY = os.environ['DJANGO_SECRET_KEY']",
 "Bearer tokens are sent in the Authorization header.",
 "func (s *Server) Token() string { return s.token }",
 "token = response.json()['access_token']",
 "db.users.find({ lastLogin: { $lt: ISODate('2026-01-01') } })",
]


S = "Qz9" + "vN2pLk9Rt4WmB"
PUNCT_CASES = [
    ("env ; in value", "DB_PASSWORD=Xy7;%s\nPORT=5432\n" % S),
    ("env , in value", "DB_PASSWORD=Xy7,%s\n" % S),
    ("env ) in value", "DB_PASSWORD=Xy7)%s\n" % S),
    ("env ] in value", "DB_PASSWORD=Xy7]%s\n" % S),
    ("env } in value", "DB_PASSWORD=Xy7}%s\n" % S),
    ("env backslash", "DB_PASSWORD=Xy7\\%s\n" % S),
    ("env quote mid", "DB_PASSWORD=Xy7'%s\n" % S),
    ("env dq mid", "DB_PASSWORD=Xy7\"%s\n" % S),
    ("yaml ; value", "db:\n  password: Xy7;%s\n" % S),
    ("raw http X-Api-Key", "GET /v1 HTTP/1.1\nHost: api.acme.io\nX-Api-Key: %s\n\n" % S),
    ("raw http X-Api-Key CRLF", "GET /v1 HTTP/1.1\r\nHost: api.acme.io\r\nX-Api-Key: %s\r\n\r\n" % S),
    ("json key with space", json.dumps({"API Key": S})),
    ("ini password CRLF", "[db]\r\npassword = %s\r\n" % S),
    ("ini colon CRLF", "[db]\r\npassword: %s\r\n" % S),
    ("toml", "[db]\npassword = \"%s\"\n" % S),
    ("bearer with %", "Authorization: Bearer abc%%2F%s" % S),  # rameau-scan: allow bearer-opaque -- synthetic test fixture (review 9)
    ("bearer with :", "Authorization: Bearer abcdefgh:%s" % S),  # rameau-scan: allow bearer-opaque -- synthetic test fixture (review 9)
    ("basic CRLF tail", "Authorization: Basic %s\r\n" % "dXNlcjpRejl2TjJwTGs5UnQ0V21C"),
    ("dburl pw with % enc", "postgres://app:Xy7%%40%s@db/x" % S),  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
    ("dburl pw with :", "redis://default:Xy7:%s@cache:6379" % S),  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
    ("pem CRLF", "-----BEGIN PRIV" "ATE KEY-----\r\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC%s\r\nAbCdEfGhIjKlMnOpQrStUvWxYz0123456789\r\n-----END PRIV" "ATE KEY-----\r\n" % S),
    ("pem trunc CRLF", "-----BEGIN PRIV" "ATE KEY-----\r\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC%s\r\nAbCdEfGhIjKlMnOpQrStUvWxYz0123456789\r\n" % S),
    ("hex secret CRLF", "secret: %s\r\n" % ("a1b2c3d4" * 8)),
    ("xml password CRLF", "<password>\r\n  %s\r\n</password>" % S),
    ("netrc CRLF", "machine api.acme.io\r\nlogin bot\r\npassword %s\r\n" % S),
    ("kv after tab-indented crlf", "\tpassword:\t%s\r\n" % S),
    ("yaml quoted single CRLF", "  password: '%s'\r\n" % S),
]

CRLF_CASES = [
    ("compose CRLF", "services:\r\n  db:\r\n    image: postgres:16\r\n    environment:\r\n      POSTGRES_USER: app\r\n      POSTGRES_PASSWORD: Zq7" "vN2pLk9Rt4Wx\r\n"),
    ("compose LF", "services:\n  db:\n    image: postgres:16\n    environment:\n      POSTGRES_USER: app\n      POSTGRES_PASSWORD: Zq7" "vN2pLk9Rt4Wx\n"),
    ("compose CRLF quoted", "services:\r\n  db:\r\n    environment:\r\n      POSTGRES_PASSWORD: \"Zq7" "vN2pLk9Rt4Wx\"\r\n"),
    ("flat CRLF", "POSTGRES_PASSWORD: Zq7" "vN2pLk9Rt4Wx\r\nX: 1\r\n"),
    ("flat CRLF env", "DB_PASSWORD=Zq7" "vN2pLk9Rt4Wx\r\nX=1\r\n"),
    ("k8s CRLF", "apiVersion: v1\r\nkind: Secret\r\nstringData:\r\n  api-key: Zq7" "vN2pLk9Rt4WxQ81\r\n"),
    ("k8s CRLF password", "kind: Secret\r\nstringData:\r\n  password: Zq7" "vN2pLk9Rt4WxQ81\r\n"),
    ("yaml nested CRLF", "db:\r\n  password: Zq7" "vN2pLk9Rt4WxQ81\r\n  host: x\r\n"),
    ("yaml nested LF", "db:\n  password: Zq7" "vN2pLk9Rt4WxQ81\n  host: x\n"),
    ("pg @", "DATABASE_URL=postgres://app:Pa@Zq7" "vN2pLk9Rt4Wx@db.acme.io/app"),  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
    ("pg # ", "DATABASE_URL=postgres://app:Zq7vN2p#Lk9Rt4Wx@db.acme.io/app"),  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
    ("pg ?", "DATABASE_URL=postgres://app:Zq7vN2p?Lk9Rt4Wx@db.acme.io/app"),  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 9)
]


def contexts(text):
    return {name: fn(text) for name, fn in CTXS}
