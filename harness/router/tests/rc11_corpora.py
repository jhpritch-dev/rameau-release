# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc11): the TENTH reviewer's corpora, ported from the review's probes (same seed, same order).

CRED    82 credential leaks: (name, text, core secret, claimed kind). Each runs in the 13 CONTEXTS below -- the
        reviewer's: plain, a code fence, CRLF, a JSON object as a string, tool-call arguments as a string and as an
        object, an Anthropic tool_result, an OpenAI `tool` message, a JSONL log, a log line with a JSON payload,
        double-escaped JSON, and the text cut off right after the secret (LF and CRLF).
FP      82 ordinary developer snippets: no hold and no mask change, as content and as tool-call arguments.
UNCLAIMED / TRUNCATED_KNOWN_MISS  the rows (and the cells) that are documented exclusions or known misses.

Every secret-shaped value is ASSEMBLED at runtime from a seeded generator -- none is a literal in this file.
"""
import base64
import json
import random
import string

_R = random.Random(1234)


def rnd(n, alphabet=string.ascii_letters + string.digits):
    return "".join(_R.choice(alphabet) for _ in range(n))


def hexs(n):
    return rnd(n, "0123456789abcdef")


L = []  # (name, text, secret, claimed_kind)


def add(name, text, secret, kind):
    L.append((name, text, secret, kind))


p1 = "Tr0ub4dor&3x!q" + rnd(4)
add("dotenv punct", "APP_ENV=production\nDATABASE_PASSWORD=%s\nREDIS_URL=redis://cache:6379\n" % p1, p1, "KEYVALUE")
k = "sk-proj-" + rnd(48)
add("export openai", 'export OPENAI_API_KEY="%s"\nexport MODEL=gpt-4o\n' % k, k, "SECRET")
k = "sk-ant-api03-" + rnd(80) + "-" + rnd(6) + "AA"
add("anthropic py", 'import anthropic\nclient = anthropic.Anthropic(api_key="%s")\n' % k, k, "SECRET")
k = "ghp_" + rnd(36)
add("ghp in remote url", "git remote set-url origin https://%s@github.com/acme/app.git\n" % k, k, "SECRET")
k = "github_pat_11A" + rnd(19) + "_" + rnd(59)
add("github fine pat yaml", "github:\n  token: %s\n  org: acme\n" % k, k, "SECRET")
ak = "AKIA" + rnd(16, "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
sk = rnd(30) + "/" + rnd(5) + "+" + rnd(3)
add("aws credentials file", "[default]\naws_access_key_id = %s\naws_secret_access_key = %s\nregion = us-east-1\n" % (ak, sk), sk, "KEYVALUE")
add("aws key id only", "[default]\naws_access_key_id = %s\n" % ak, ak, "SECRET")
p = "Gx7!kq$Zp2" + rnd(4)
add("postgres url punct", 'engine = create_engine("postgresql://app:%s@db.acme.io:5432/app")\n' % p, p, "DBURL")  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 10)
p = "Pa55w0rd-" + rnd(8)
add("mongo srv", "MONGO_URI=mongodb+srv://svc:%s@cluster0.ab12c.mongodb.net/test?retryWrites=true\n" % p, p, "DBURL")  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 10)
jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9." + rnd(60, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") + "." + rnd(43, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
add("curl jwt bearer", 'curl -s https://api.acme.io/v1/me \\\n  -H "Authorization: Bearer %s"\n' % jwt, jwt, "JWT")
b = base64.b64encode(("admin:" + rnd(14)).encode()).decode()
add("http dump basic", "GET /admin HTTP/1.1\nHost: api.acme.io\nAuthorization: Basic %s\nAccept: */*\n" % b, b, "AUTHHEADER")
body = "\n".join(rnd(64, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/") for _ in range(6))
add("rsa pem", "-----BEGIN RSA PRIV" "ATE KEY-----\n%s\n-----END RSA PRIV" "ATE KEY-----\n" % body, body.split("\n")[2], "PEM")
add("truncated pem", "$ head -n 4 ~/.ssh/id_rsa\n-----BEGIN OPENSSH PRIV" "ATE KEY-----\n%s" % "\n".join(body.split("\n")[:3]), body.split("\n")[1], "PEM")
k = "xoxb-" + rnd(12, "0123456789") + "-" + rnd(13, "0123456789") + "-" + rnd(24)
add("slack yaml", "slack:\n  bot_token: %s\n  channel: '#alerts'\n" % k, k, "SECRET")
k = "sk_live_" + rnd(24)
add("stripe js", "const stripe = require('stripe')('%s');\n" % k, k, "SECRET")
k = "AIza" + rnd(35, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")
add("firebase json", '{\n  "apiKey": "%s",\n  "authDomain": "acme-app.firebaseapp.com"\n}' % k, k, "SECRET")
k = "hf_" + rnd(34)
add("hf login", "from huggingface_hub import login\nlogin(token=\"%s\")\n" % k, k, "SECRET")
k = "npm_" + rnd(36)
add("npmrc", "//registry.npmjs.org/:_authToken=%s\nalways-auth=true\n" % k, k, "SECRET")
k = "glpat-" + rnd(20)
add("gitlab ci", "variables:\n  GITLAB_TOKEN: \"%s\"\n" % k, k, "SECRET")
p = "s3cr3t!Pa" + rnd(6)
add("compose list env", "services:\n  db:\n    image: postgres:16\n    environment:\n      - POSTGRES_USER=app\n      - POSTGRES_PASSWORD=%s\n" % p, p, "KEYVALUE")
p = "hunter2-Prod!" + rnd(4)
add("k8s stringData", "apiVersion: v1\nkind: Secret\nmetadata:\n  name: db\nstringData:\n  password: \"%s\"\n" % p, p, "KEYVALUE")
p = "django-insecure-8k#v$n" + rnd(20, "abcdefghijklmnopqrstuvwxyz0123456789!@#%^&*(-_=+)")
add("django secret key", "DEBUG = False\nSECRET_KEY = '%s'\nALLOWED_HOSTS = ['*']\n" % p, p, "KEYVALUE")
p = "Zx9!kL2@pq" + rnd(4)
add("json config db_password", '{\n  "db_host": "db",\n  "db_password": "%s"\n}' % p, p, "KEYVALUE")
p = "Qw3rty!@#" + rnd(5)
add("log line password=", "2026-12-01T10:00:00Z INFO auth: retrying login user=svc password=%s attempt=2\n" % p, p, "KEYVALUE")
h = hexs(64)
add("hex api secret yaml", "provider:\n  api_secret: %s\n" % h, h, "HEXSECRET")
k = "SK" + hexs(32)
add("twilio sid", "TWILIO_API_KEY_SID=%s\n" % k, k, "SECRET")
k = "SG." + rnd(22, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") + "." + rnd(43, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
add("sendgrid", "sg = SendGridAPIClient('%s')\n" % k, k, "SECRET")
p = "S3cret!pass" + rnd(4)
add("curl -u", "curl -u admin:%s https://jenkins.acme.io/api/json\n" % p, p, "KEYVALUE")
p = "W1nter#2026" + rnd(3)
add("netrc", "machine api.acme.io\n  login bob\n  password %s\n" % p, p, "KEYVALUE")
p = "mvn" + rnd(10) + "!"
add("maven settings xml", "<servers>\n  <server>\n    <id>nexus</id>\n    <username>deploy</username>\n    <password>%s</password>\n  </server>\n</servers>\n" % p, p, "KEYVALUE")
p = "p@ss;w0rd" + rnd(4)
add("php define", "<?php\ndefine('DB_USER', 'app');\ndefine('DB_PASSWORD', '%s');\n" % p, p, "KEYVALUE")
p = "Xy!9" + rnd(10)
add("sql create user", "CREATE USER app WITH PASSWORD '%s';\nGRANT ALL ON DATABASE app TO app;\n" % p, p, "KEYVALUE")
p = rnd(16)
add("go :=", "func main() {\n\tdbPassword := \"%s\"\n\tconnect(dbPassword)\n}\n" % p, p, "KEYVALUE")
p = rnd(12) + "!x"
add("cli --password", "$ mysqldump --user=root --password=%s app > dump.sql\n" % p, p, "KEYVALUE")
k = base64.b64encode(bytes(range(64))).decode()
add("azure conn str", "AZURE_STORAGE=DefaultEndpointsProtocol=https;AccountName=acmestore;AccountKey=%s;EndpointSuffix=core.windows.net\n" % k, k, "KEYVALUE")
u = "https://hooks.slack.com/services/T" + rnd(8).upper() + "/B" + rnd(8).upper() + "/" + rnd(24)
add("slack webhook", "WEBHOOK = \"%s\"\n" % u, u[-24:], "SECRET")
add("json number pw", '{"user": "svc", "password": 84729163}', "84729163", "KEYVALUE")
t = rnd(20) + "+/" + rnd(10) + "=="
add("bearer b64", "requests.get(url, headers={'Authorization': 'Bearer %s'})\n" % t, t, "BEARER")
t = hexs(40)
add("drf token header", "Authorization: Token %s\n" % t, t, "AUTHHEADER")
t = rnd(32)
add("x-api-key header", "X-Api-Key: %s\nContent-Type: application/json\n" % t, t, "KEYVALUE")
p = rnd(14)
add("ruby hash", "config = { 'username' => 'svc', 'password' => '%s' }\n" % p, p, "KEYVALUE")
p = rnd(10) + "%"
add("PGPASSWORD", "PGPASSWORD=%s psql -h db -U app app\n" % p, p, "KEYVALUE")
t = "ya29." + rnd(60, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
add("google ya29", "access_token = '%s'\n" % t, t, "SECRET")
# punctuation-heavy / escaping attacks
p = 'a"Qz9' + rnd(8)
add("json pw with quote", '{"password": "%s"}' % p.replace('"', '\\"'), p, "KEYVALUE")
p = "C0rr\\ect" + rnd(6)
add("json pw with backslash", '{"password": "%s"}' % p.replace("\\", "\\\\"), p, "KEYVALUE")
p = "abc#def" + rnd(8)
add("dotenv hash in value", "DB_PASSWORD=%s\n" % p, p, "KEYVALUE")
p = "correct horse battery " + rnd(6)
add("quoted pw with spaces", 'PASSWORD="%s"\n' % p, p, "KEYVALUE")
p = rnd(8) + " " + rnd(8)
add("yaml pw with space unquoted", "db:\n  password: %s\n" % p, p, "KEYVALUE")
p = rnd(6) + "'" + rnd(8)
add("py pw double quoted with apostrophe", 'password = "%s"\n' % p, p, "KEYVALUE")
p = rnd(5) + "&" + rnd(9)
add("url query password with amp-encoded", "https://api.acme.io/login?user=bob&password=%s\n" % p.replace("&", "%26"), p.replace("&", "%26"), "KEYVALUE")
p = rnd(12) + "/x" + rnd(4)
add("dburl with slash pw (known miss)", "mysql://root:%s@db:3306/app\n" % p, p, "UNCLAIMED")  # rameau-scan: allow url-basic-auth -- synthetic test fixture (review 10)
p = rnd(10) + "=" + rnd(6)
add("pw containing =", "DB_PASSWORD=%s\n" % p, p, "KEYVALUE")
p = rnd(10) + "," + rnd(6)
add("pw containing comma", "DB_PASSWORD=%s\n" % p, p, "KEYVALUE")
p = rnd(9) + "}" + rnd(7)
add("pw containing brace", "DB_PASSWORD=%s\n" % p, p, "KEYVALUE")
p = rnd(9) + " #" + rnd(7)
add("ini pw with ' #'", "[database]\npassword = %s\n" % p, p, "KEYVALUE")
p = rnd(10) + "\\n" + rnd(6)
add("pw containing literal backslash-n", "DB_PASSWORD=%s\n" % p, p, "KEYVALUE")
p = rnd(9) + "$" + rnd(7)
add("pw containing $", "DB_PASSWORD='%s'\n" % p, p, "KEYVALUE")
p = rnd(8) + "${" + rnd(6) + "}"
add("pw containing ${", "DB_PASSWORD='%s'\n" % p, p, "KEYVALUE")
p = "<" + rnd(12) + ">"
add("pw in angle brackets", "password: '%s'\n" % p, p, "KEYVALUE")
p = rnd(12) + "..."
add("pw ending ...", "api_key = \"%s\"\n" % p, p, "KEYVALUE")
p = "xxxx" + rnd(14)
add("pw starting xxxx", "password = \"%s\"\n" % p, p, "KEYVALUE")
p = "sk-" + "x" * 8 + rnd(20)
add("sk- then xxxx then real", "OPENAI_API_KEY=%s\n" % p, p, "SECRET/KEYVALUE")
p = rnd(14) + "EXAMPLE" + rnd(4)
add("pw containing EXAMPLE", "password = \"%s\"\n" % p, p, "KEYVALUE")
k = "AKIA" + rnd(12, "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567") + "EXAM"
p = rnd(8) + "EXAMPLEKEY" + rnd(22)
add("aws secret containing EXAMPLEKEY", "aws_secret_access_key = %s\n" % p, p, "KEYVALUE")
p = rnd(16)
add("bearer lowercase in json", '{"headers": {"authorization": "bearer %s"}}' % p, p, "AUTHHEADER")
p = rnd(16)
add("pw in markdown code inline", "Set `DB_PASSWORD=%s` in your env.\n" % p, p, "KEYVALUE")
p = rnd(16)
add("tf variable default", 'variable "db_password" {\n  default = "%s"\n}\n' % p, p, "KEYVALUE")
p = rnd(16)
add("toml", '[database]\npassword = "%s"\n' % p, p, "KEYVALUE")
p = rnd(16)
add("kotlin val", 'val apiKey = "%s"\n' % p, p, "KEYVALUE")
p = rnd(16)
add("java string field", 'private static final String API_TOKEN = "%s";\n' % p, p, "KEYVALUE")
p = rnd(16)
add("csharp", 'var connectionPassword = @"%s";\n' % p, p, "KEYVALUE")
p = rnd(20)
add("powershell var", '$env:API_KEY = "%s"\n' % p, p, "KEYVALUE")
p = rnd(20)
add("docker run -e", "docker run -e POSTGRES_PASSWORD=%s -d postgres\n" % p, p, "KEYVALUE")
p = rnd(20)
add("helm --set", "helm install app ./chart --set db.password=%s\n" % p, p, "KEYVALUE")
p = rnd(20)
add("kubectl create secret", "kubectl create secret generic db --from-literal=password=%s\n" % p, p, "KEYVALUE")
p = rnd(20)
add("gh secret set", "gh secret set API_TOKEN --body \"%s\"\n" % p, p, "KEYVALUE?")
p = rnd(20)
add("yaml nested deeper indent tab", "app:\n\tauth:\n\t\tclient_secret: %s\n" % p, p, "KEYVALUE")
p = rnd(20)
add("python dict kwargs", "conn = psycopg2.connect(host='db', user='app', password='%s')\n" % p, p, "KEYVALUE")
p = rnd(20)
add("js object", "const cfg = { user: 'app', password: '%s' };\n" % p, p, "KEYVALUE")
p = rnd(20)
add("env with export and spaces", "export DB_PASSWORD = '%s'\n" % p, p, "KEYVALUE")
p = rnd(20)
add("yaml key quoted", '"db_password": %s\n' % p, p, "KEYVALUE")
p = rnd(20)
add("properties colon", "spring.datasource.password:%s\n" % p, p, "KEYVALUE")
CRED = L

# ---- ordinary developer snippets (must NOT hold) ----
FP = [
    "def add(a, b):\n    return a + b\n",
    "for i in range(10):\n    print(i)\n",
    "const x = arr.map(v => v * 2);\n",
    "SELECT id, name FROM users WHERE created_at > NOW() - INTERVAL '7 days';\n",
    "git log --oneline -5\n3f2a1bc fix: handle empty list\n9e8d7c6 feat: add retry\n",
    "docker build -t myapp:latest .\ndocker run -p 8080:8080 myapp:latest\n",
    "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: web\nspec:\n  replicas: 3\n",
    "FROM python:3.11-slim\nWORKDIR /app\nCOPY . .\nRUN pip install -r requirements.txt\n",
    "import os\nTOKEN = os.environ['GITHUB_TOKEN']\n",
    "password = getpass.getpass('Password: ')\n",
    "if user.password_hash != hash_pw(password):\n    raise AuthError()\n",
    "token = request.headers.get('Authorization', '').removeprefix('Bearer ')\n",
    "const token = await getAccessToken(scopes);\n",
    "func Login(user, password string) error {\n\treturn db.Check(user, password)\n}\n",
    "let api_key = std::env::var(\"API_KEY\").expect(\"set API_KEY\");\n",
    "class User(BaseModel):\n    email: str\n    password: SecretStr\n",
    "interface Creds { username: string; password: string; }\n",
    "sha256sum dist/app.tar.gz\n9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08  dist/app.tar.gz\n",
    "commit 4b825dc642cb6eb9a060e54bf8d69288fbee4904\nAuthor: Dev <dev@example.com>\n",
    "npm ERR! code ERESOLVE\nnpm ERR! ERESOLVE unable to resolve dependency tree\n",
    "Traceback (most recent call last):\n  File \"app.py\", line 3, in <module>\nKeyError: 'token'\n",
    "env:\n  GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}\n",
    "DB_PASSWORD=${DB_PASSWORD}\n",
    "password: changeme\n",
    "api_key = \"YOUR_API_KEY_HERE\"\n",
    "max_tokens=4096, temperature=0.2\n",
    "token_type: bearer\nexpires_in: 3600\n",
    "The password policy requires 12 characters.\n",
    "Use a bearer token in the Authorization header.\n",
    "import hashlib\nh = hashlib.md5(b'abc').hexdigest()\n",
    "uuid = 550e8400e29b41d4a716446655440000\n",
    "curl https://api.github.com/repos/octocat/hello-world\n",
    "kubectl get pods -n kube-system\n",
    "pip install requests==2.32.3\n",
    "version = \"1.2.3.4\"\n",
    "ssh git@github.com\n",
    "  File \"/usr/lib/python3.11/json/decoder.py\", line 355\n",
    "const [state, setState] = useState(null);\n",
    "public String getPassword() { return this.password; }\n",
    "export const authToken = writable<string | null>(null);\n",
    "@app.post('/login')\nasync def login(form: OAuth2PasswordRequestForm = Depends()):\n    ...\n",
    "resource \"aws_instance\" \"web\" {\n  ami = \"ami-0c55b159cbfcd1f0\"\n  instance_type = \"t3.micro\"\n}\n",
    "SET search_path TO app, public;\n",
    "location / {\n    proxy_pass http://upstream;\n}\n",
    "while read line; do echo \"$line\"; done < file.txt\n",
    "x := map[string]int{\"a\": 1}\n",
    "fn main() { println!(\"hello\"); }\n",
    "requests.post(url, json={'username': user, 'password': pw})\n",
    "secretKeyRef:\n  name: db\n  key: password\n",
    "password_reset_token_ttl: 3600\n",
    "auth: true\n",
    "Cache-Control: no-cache\nContent-Length: 348\n",
    "ETag: \"33a64df551425fcc55e4d42a148795d9f25f89d4\"\n",
    "Digest: sha256:4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945\n",
    "request_id=7c9e6679742540de944be07fc1b6d6c6\n",
    "const passwordInput = document.querySelector('#password');\n",
    "def check_token(token: str) -> bool:\n    return token in VALID\n",
    "matrix:\n  python-version: ['3.10', '3.11', '3.12']\n",
    "README: run `make test` before pushing.\n",
    "SELECT * FROM accounts WHERE password = $1;\n",
    "<input type=\"password\" name=\"password\" required>\n",
    "mysql -u root -p\n",
    "Bearer authentication is described in RFC 6750.\n",
    "x-request-id: 9b1deb4d3b7d4bad9bdd2b0d7b3dcb6d\n",
    "@media (max-width: 600px) { .nav { display: none; } }\n",
    "logger.info('token refreshed for %s', user_id)\n",
    "assert resp.json()['token_type'] == 'bearer'\n",
    "image: nginx@sha256:0d17b565c37bcbd895e9d92315a05c1c3c9a29f762b011a10c54a66cd53c9b31\n",
    "secret_name: db-credentials\n",
    "const key = `${prefix}:${id}`;\n",
    "SECRET_KEY = os.getenv('SECRET_KEY', '')\n",
    "password: !vault |\n  $ANSIBLE_VAULT;1.1;AES256\n",
    "client_secret: <your-client-secret>\n",
    "{\"error\": \"invalid_grant\", \"error_description\": \"Bad credentials\"}\n",
    "def __init__(self, token=None):\n    self.token = token\n",
    "OPENAI_API_KEY=sk-...\n",
    "aws configure set region us-west-2\n",
    "data = {'grant_type': 'client_credentials', 'scope': 'read'}\n",
    "Set PASSWORD in the .env file and restart.\n",
    "for (const [key, value] of Object.entries(obj)) {}\n",
    "printf '%s\\n' \"$@\"\n",
    "@@ -1,4 +1,5 @@\n-old line\n+new line\n",
]

# ---- classification -----------------------------------------------------------------------------------
# Not claimed: documented exclusions (a template in angle brackets, anything containing EXAMPLE) and known misses
# (an unquoted value with a space after `:`, a DB URL password containing `/`, Terraform `default`, `gh --body`).
UNCLAIMED = frozenset({
    "yaml pw with space unquoted", "dburl with slash pw (known miss)", "pw in angle brackets",
    "pw containing EXAMPLE", "aws secret containing EXAMPLEKEY", "tf variable default", "gh secret set",
})
# Known miss (rc11, documented): a connection URL cut off before `@host` reads like `scheme://host:port`.
TRUNCATED_KNOWN_MISS = frozenset({"postgres url punct", "mongo srv"})
TRUNC_CTXS = frozenset({"truncated", "truncated_crlf"})


def contexts(text, secret):
    """The reviewer's thirteen contexts for one leak (the two truncated ones need the secret's position)."""
    out = {}
    out["plain"] = [{"role": "user", "content": text}]
    out["fence"] = [{"role": "user", "content": "Why does this fail?\n```\n" + text + "\n```\n"}]
    out["crlf"] = [{"role": "user", "content": text.replace("\n", "\r\n")}]
    out["json_obj_str"] = [{"role": "user", "content": json.dumps({"file": "cfg", "content": text})}]
    out["tool_args_str"] = [{"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "write_file", "arguments": json.dumps({"path": "cfg", "content": text})}}]}]
    out["tool_args_obj"] = [{"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "write_file", "arguments": {"path": "cfg", "content": text}}}]}]
    out["tool_result"] = [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": text}]}]
    out["openai_tool_msg"] = [{"role": "tool", "tool_call_id": "c1", "content": text}]
    out["jsonl"] = [{"role": "user", "content": "\n".join([json.dumps({"lvl": "info", "msg": "start"}),
                     json.dumps({"lvl": "debug", "msg": text}), json.dumps({"lvl": "info", "msg": "done"})])}]
    out["log_prefixed_json"] = [{"role": "user", "content": "2026-12-01 10:00:01 DEBUG payload=" +
                                 json.dumps({"cfg": text}) + " len=42"}]
    out["double_esc"] = [{"role": "user", "content": json.dumps(json.dumps({"content": text}))}]
    i = text.find(secret)
    if i >= 0:
        out["truncated"] = [{"role": "user", "content": text[: i + len(secret)]}]
        out["truncated_crlf"] = [{"role": "user", "content": text[: i + len(secret)].replace("\n", "\r\n")}]
    return out


def serial_forms(obj):
    """The payload as JSON, and unescaped once, twice and three times (a remnant hidden behind escapes counts)."""
    s = json.dumps(obj, ensure_ascii=False)
    forms = [s]
    t = s
    for _ in range(3):
        t = (t.replace("\\\\", "\x00").replace('\\"', '"').replace("\\n", "\n").replace("\\r", "\r")
             .replace("\\/", "/").replace("\x00", "\\"))
        forms.append(t)
    return forms


def leaked(obj, secret, w=10):
    """A `w`-character window of `secret` found in the payload (any escape depth), or None."""
    forms = serial_forms(obj)
    wins = [secret] if len(secret) <= w else [secret[i:i + w] for i in range(len(secret) - w + 1)]
    for win in wins:
        for f in forms:
            if win in f:
                return win
    return None
