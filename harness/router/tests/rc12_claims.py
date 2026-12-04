# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc12): the README's credential claims as DATA, so the docs and the tests cannot drift.

Every backticked example in the "catches" column of a credential row of README.md ("What the filter catches") must be
named by a CLAIM below (`covers`), or listed in NOT_AN_EXAMPLE with the reason it is not a standalone example.
`test_rc12_generated_matrix.py` parses the README and fails when a span is unaccounted for -- so a new claim in the
docs cannot ship without a generated test, and a claim removed from the docs leaves a stale `covers` entry that also
fails.

Each CLAIM is a small realistic file or snippet holding one credential (`secret`), assembled at runtime from a seeded
generator (no secret-shaped literal sits in this file). The generator runs every claim through every CONTEXT, on the
default path and under each documented override, in both trees.
"""
import base64
import random
import string

_R = random.Random(20261202)
_ALNUM = string.ascii_letters + string.digits
_B64 = string.ascii_letters + string.digits + "+/"
_URLSAFE = string.ascii_letters + string.digits + "_-"


def rnd(n, alphabet=_ALNUM):
    return "".join(_R.choice(alphabet) for _ in range(n))


def mixed(n):
    """A value with both cases and a digit (reads as key material, not as an identifier or a word)."""
    return "Q" + rnd(n - 3) + "z7"


def hexs(n):
    return rnd(n, "0123456789abcdef")


CLAIMS = []      # dicts: id, kind, covers, text, secret


def claim(cid, kind, covers, text, secret):
    assert secret in text, cid
    CLAIMS.append({"id": cid, "kind": kind, "covers": list(covers), "text": text, "secret": secret})


# ---------------------------------------------------------------------------------------------- SECRET (provider keys)
def _tok(cid, prefix, body, covers, wrap="client = Client(api_key=\"%s\")\nclient.ping()\n"):
    t = prefix + body
    claim(cid, "SECRET", covers, wrap % t, t)


_tok("sk-ant", "sk-" "ant-api03-", rnd(80), ["sk-ant-"])
_tok("sk-proj", "sk-" "proj-", rnd(48), ["sk-proj-"])
_tok("sk-svcacct", "sk-" "svcacct-", rnd(48), ["sk-svcacct-"])
_tok("sk-admin", "sk-" "admin-", rnd(48), ["sk-admin-"])
_tok("sk-None", "sk-" "None-", rnd(48), ["sk-None-"])
_tok("sk-legacy", "sk-", rnd(48), ["sk-"])
_tok("github_pat", "github" "_pat_", "11A" + rnd(19) + "_" + rnd(59), ["github_pat_"])
for _p in ("ghp", "gho", "ghu", "ghs", "ghr"):
    _tok(_p, _p + "_", rnd(36), [_p + "_"], wrap="git remote set-url origin https://%s@github.com/acme/app.git\n")
_tok("glpat", "glpat" "-", rnd(20), ["glpat-"])
_tok("AIza", "AI" "za", rnd(35, _URLSAFE), ["AIza..."], wrap='{\n  "apiKey": "%s",\n  "projectId": "acme"\n}')
_tok("hf", "hf" "_", rnd(34), ["hf_..."])
_tok("sk_live", "sk_" "live_", rnd(24), ["sk_live_"], wrap="const stripe = require('stripe')('%s');\n")
_tok("sk_test", "sk_" "test_", rnd(24), ["sk_test_"], wrap="const stripe = require('stripe')('%s');\n")
_tok("rk_live", "rk_" "live_", rnd(24), ["rk_live_"], wrap="const stripe = require('stripe')('%s');\n")
_tok("xoxb", "xo" "xb-", rnd(12, string.digits) + "-" + rnd(13, string.digits) + "-" + rnd(24), ["xoxb-"],
     wrap="slack:\n  bot_token: %s\n  channel: alerts\n")
_tok("xoxp", "xo" "xp-", rnd(12, string.digits) + "-" + rnd(13, string.digits) + "-" + rnd(24), ["xoxp-"],
     wrap="slack:\n  user_token: %s\n")
_tok("AKIA", "AK" "IA", rnd(16, "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"), ["AKIA"],
     wrap="[default]\naws_access_key_id = %s\nregion = us-east-1\n")
_tok("ASIA", "AS" "IA", rnd(16, "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"), ["ASIA"],
     wrap="[default]\naws_access_key_id = %s\nregion = us-east-1\n")
_tok("sk-or-v1", "sk-" "or-v1-", hexs(64), ["sk-or-v1-"])
_tok("npm", "npm" "_", rnd(36), ["npm_"], wrap="//registry.npmjs.org/:_authToken=%s\nalways-auth=true\n")
_tok("ya29", "ya" "29.", rnd(60, _URLSAFE), ["ya29."], wrap="access_token = '%s'\n")
_tok("sendgrid", "S" "G.", rnd(22, _URLSAFE) + "." + rnd(43, _URLSAFE), ["SG."],
     wrap="sg = SendGridAPIClient('%s')\n")
_tok("twilio", "S" "K", hexs(32), ["SK"], wrap="TWILIO_API_KEY_SID=%s\n")
_hook = "https://hooks.slack.com/services/T" + rnd(8).upper() + "/B" + rnd(8).upper() + "/" + rnd(24)
claim("slack-webhook", "SECRET", ["hooks.slack.com/services/..."], 'WEBHOOK = "%s"\n' % _hook, _hook[-24:])


# ---------------------------------------------------------------------------------------------- KEYVALUE
def _kv(cid, covers, text_tpl, secret=None):
    s = secret or mixed(18)
    claim(cid, "KEYVALUE", covers, text_tpl % s, s)


_kv("dotenv", ["=", "password", "DB_PASSWORD"], "APP_ENV=production\nDB_PASSWORD=%s\nREDIS_URL=redis://cache:6379\n")
_kv("yaml", [":"], "db:\n  host: db\n  password: %s\n  port: 5432\n")
_kv("php-arrow", ["=>", "'password' => '...'"], "$cfg = [\n  'user' => 'app',\n  'password' => '%s',\n];\n")
_kv("db_pass", ["DB_PASS"], "DB_PASS=%s\n")
_kv("mysql_pwd", ["MYSQL_PWD"], "export MYSQL_PWD=%s\nmysql -u root app\n")
_kv("postgres_password", ["POSTGRES_PASSWORD:"], "environment:\n  POSTGRES_USER: app\n  POSTGRES_PASSWORD: %s\n")
_kv("passphrase", ["passphrase"], "ssh:\n  key_file: id_ed25519\n  passphrase: \"%s\"\n")
_kv("client_secret", ["client_secret"], "oauth:\n  client_id: web-app\n  client_secret: %s\n")
_kv("github_token", ["GITHUB_TOKEN"], "GITHUB_TOKEN=%s\n")
_kv("openai_api_key", ["OPENAI_API_KEY"], "OPENAI_API_KEY=%s\n")
_kv("aws_secret", ["AWS_SECRET_ACCESS_KEY"], "AWS_ACCESS_KEY_ID=x\nAWS_SECRET_ACCESS_KEY=%s\n",
    secret=rnd(30) + "/" + rnd(5) + "+" + rnd(3))
_kv("json-api-key", ['"api-key": "..."'], '{\n  "endpoint": "https://api.acme.io",\n  "api-key": "%s"\n}')
_kv("camel-clientSecret", ["clientSecret"], "const cfg = { clientId: 'web', clientSecret: '%s' };\n")
_kv("camel-accessToken", ["accessToken"], "this.accessToken = \"%s\";\n")
_kv("camel-dbPassword", ["dbPassword"], "dbPassword: %s\n")
_kv("camel-apiToken", ["apiToken"], "apiToken = \"%s\"\n")
_kv("camel-openaiApiKey", ["openaiApiKey"], "openaiApiKey: \"%s\",\n")
_kv("glued-PGPASSWORD", ["PGPASSWORD"], "PGPASSWORD=%s psql -h db -U app app\n")
_kv("glued-apikey", ["apikey"], "apikey=%s\n")
_kv("cli-password", ["--password X"], "$ mysqldump --user=root --password %s app > dump.sql\n")
_kv("cli-token", ["--token=X"], "$ tool deploy --token=%s --env prod\n")
_kv("cli-api-key", ['--api-key "X"'], '$ client --api-key "%s" list\n')
_kv("escaped-json-pair", ['{\\"password\\": \\"...\\"}'], 'log: payload="{\\"user\\": \\"app\\", \\"password\\": \\"%s\\"}"\n')
claim("short-admin", "KEYVALUE", ["password=admin"], "password=adminzz\n", "adminzz")
claim("short-pw", "KEYVALUE", ["MYSQL_ROOT_PASSWORD=pw"], "MYSQL_ROOT_PASSWORD=pw9\n", "pw9")
claim("short-1234", "KEYVALUE", ["password=1234"], "password=1234\n", "1234")
_kv("compose-environment", ["environment:", "- POSTGRES_PASSWORD=..."],
    "services:\n  db:\n    image: postgres:16\n    environment:\n      - POSTGRES_USER=app\n      - POSTGRES_PASSWORD=%s\n")
_kv("k8s-stringData", ["stringData:"], "apiVersion: v1\nkind: Secret\nmetadata:\n  name: db\nstringData:\n  password: \"%s\"\n")
_b64v = base64.b64encode(mixed(18).encode()).decode()
claim("k8s-data", "KEYVALUE", ["data:"],
      "apiVersion: v1\nkind: Secret\nmetadata:\n  name: db\ndata:\n  password: %s\n" % _b64v, _b64v)
_kv("go-walrus", [":="], "func main() {\n\tdbPassword := \"%s\"\n\tconnect(dbPassword)\n}\n")
_kv("py-bytes", ["b'...'"], "SECRET_KEY = b'%s'\n")
_kv("py-raw", ['r"..."'], 'password = r"%s"\n')
_kv("py-fstring", ['f"..."'], 'api_token = f"%s"\n')
_kv("cs-verbatim", ['@"..."'], 'var connectionPassword = @"%s";\n')
_kv("method-on-literal", ['"...".encode()'], 'secret = "%s".encode()\n')
_kv("query-api_key", ["?api_key=..."], "curl 'https://api.acme.io/v1/items?api_key=%s&limit=10'\n")
_kv("query-token", ["&token=..."], "GET /export?format=csv&token=%s HTTP/1.1\n")
_kv("npmrc-authToken", ["_", ".npmrc", "_authToken="], "registry=https://npm.acme.io/\n_authToken=%s\n")
_kv("curl-header-api-key", ["curl -H 'X-API-Key: ...'"], "curl -H 'X-API-Key: %s' https://api.acme.io/v1/me\n")
_kv("dockerfile-env", ["ENV KEY value"], "FROM python:3.12\nENV API_TOKEN %s\nCMD [\"python\", \"app.py\"]\n")
_kv("curl-u", ["curl -u user:pass"], "curl -u admin:%s https://jenkins.acme.io/api/json\n")
_kv("netrc", [".netrc", "password", "machine"], "machine api.acme.io\n  login bob\n  password %s\n")
_auth = base64.b64encode(("deploy:" + mixed(16)).encode()).decode()
claim("docker-config-auth", "KEYVALUE", ["config.json", '"auth"'],
      '{\n  "auths": {\n    "registry.acme.io": {\n      "auth": "%s"\n    }\n  }\n}' % _auth, _auth)
_kv("xml-password", ["<password>...</password>"],
    "<servers>\n  <server>\n    <id>nexus</id>\n    <password>%s</password>\n  </server>\n</servers>\n")
_kv("php-define", ["define('DB_PASSWORD', '...')"], "<?php\ndefine('DB_USER', 'app');\ndefine('DB_PASSWORD', '%s');\n")
_kv("sql-identified-by", ["IDENTIFIED BY '...'"], "CREATE USER 'app'@'%%' IDENTIFIED BY '%s';\n")
_kv("sql-with-password", ["WITH PASSWORD '...'"], "CREATE USER app WITH PASSWORD '%s';\nGRANT ALL ON DATABASE app TO app;\n")
_kv("aws-console-label", ["Secret access key: ..."], "Access key ID: AKIAEXAMPLE\nSecret access key: %s\n",
    secret=rnd(30) + "/" + rnd(5) + "+" + rnd(3))
_kv("sql-alter-role", ["CREATE", "ALTER ROLE", "USER ... [WITH] [LOGIN] [ENCRYPTED] PASSWORD '...'"],
    "ALTER ROLE app WITH LOGIN ENCRYPTED PASSWORD '%s';\n")
_kv("sql-psql-c", ['psql -c "..."'], "psql -c \"CREATE USER app WITH PASSWORD '%s';\"\n")
_kv("mysql-set-password", ["SET PASSWORD [FOR ...] = '...'"], "SET PASSWORD FOR 'app'@'localhost' = '%s';\n")
_kv("punct-semicolon", ["DB_PASSWORD=Xy7;Qz9..."], "DB_PASSWORD=%s\n", secret="Xy7;" + mixed(14))
for _i, _c in enumerate([",", ")", "]", "}", "'", '"']):
    _kv("punct-inner-%d" % _i, [", ) ] } ' \""] if _i == 0 else [], "DB_PASSWORD=%s\n", secret="Xy7" + _c + mixed(14))
_kv("punct-trailing", ["password: hunter2},"], "cfg = {password: %s},\n")
_kv("azure-accountkey", ["AccountKey="],
    "AZURE=DefaultEndpointsProtocol=https;AccountName=acme;AccountKey=%s;EndpointSuffix=core.windows.net\n",
    secret=base64.b64encode(bytes(_R.randrange(256) for _ in range(48))).decode())
_kv("azure-sharedaccesskey", ["SharedAccessKey="],
    "Endpoint=sb://acme.servicebus.windows.net/;SharedAccessKeyName=root;SharedAccessKey=%s\n",
    secret=base64.b64encode(bytes(_R.randrange(256) for _ in range(32))).decode())
claim("json-number", "KEYVALUE", ['{"password": 84729163}'], '{"user": "svc", "password": 84729163}', "84729163")
_q = mixed(15)
claim("escaped-quote", "KEYVALUE", ['DB_PASSWORD="Zq\\"Lk8..."'], 'DB_PASSWORD="Zq\\"%s"\n' % _q, _q)
_kv("truncated-sq", ["SECRET_KEY = 'Qyk4..."], "DEBUG = False\nSECRET_KEY = '%s")
_kv("truncated-xml", ["<password>..."], "<servers>\n  <server>\n    <password>%s")
_kv("truncated-define", ["define('DB_PASSWORD', '..."], "<?php\ndefine('DB_PASSWORD', '%s")
_kv("truncated-sql", ["PASSWORD '..."], "CREATE USER app WITH PASSWORD '%s")
_kv("escaped-prefixed-at", ['@\\"...\\"'], 'DEBUG src="var connectionPassword = @\\"%s\\";" end\n')
_kv("escaped-prefixed-r", ['r\\"...\\"'], '{"code": "db_password = r\\"%s\\""}\n')


# ---------------------------------------------------------------------------------------------- AUTHHEADER / BEARER
def _ah(cid, kind, covers, tpl, secret=None):
    s = secret or rnd(24) + "+/" + rnd(10) + "=="
    claim(cid, kind, covers, tpl % s, s)


_ah("authz-basic", "AUTHHEADER", ["Authorization: Basic|Bearer|Token ..."],
    "GET /admin HTTP/1.1\nHost: api.acme.io\nAuthorization: Basic %s\nAccept: */*\n",
    secret=base64.b64encode(("admin:" + mixed(14)).encode()).decode())
_ah("authz-token", "AUTHHEADER", [], "Authorization: Token %s\n", secret=hexs(40))
_ah("bare-bearer", "BEARER", ["Bearer <token>"], "DEBUG sending request with Bearer %s to upstream\n")
_ah("authz-json", "AUTHHEADER", ['{"Authorization": "Basic ..."}'], '{"headers": {"Authorization": "Basic %s"}}',
    secret=base64.b64encode(("svc:" + mixed(14)).encode()).decode())
_ah("authz-py-dict", "AUTHHEADER", ["{'Authorization': 'Token ...'}"], "requests.get(u, headers={'Authorization': 'Token %s'})\n",
    secret=hexs(40))
_ah("authz-subscript", "AUTHHEADER", ['headers["Authorization"] = "..."'], 'headers["Authorization"] = "Bearer %s"\n')
_ah("authz-go", "AUTHHEADER", ['req.Header.Set("Authorization", "...")'], 'req.Header.Set("Authorization", "Bearer %s")\n')
_ah("authz-proxy", "AUTHHEADER", ["authorization", "proxy-authorization", "Proxy-Authorization:"],
    "Proxy-Authorization: Basic %s\n", secret=base64.b64encode(("p:" + mixed(14)).encode()).decode())
_ah("authz-b64-chars", "AUTHHEADER", ["+", "/", "="], "Authorization: Bearer %s\n")
_ah("authz-escaped-slash", "AUTHHEADER", ["\\/"], '{"h":{"Authorization":"Basic %s"}}',
    secret="YWRtaW46czNj" + "\\/" + "cjN0UGFzcw==")
_ah("bearer-percent", "BEARER", ["%2F"], "Authorization: Bearer %s\n", secret=rnd(16) + "%2F" + rnd(14))
_ah("bearer-colon", "BEARER", [":"], "x-auth: Bearer %s\n", secret=rnd(14) + ":" + rnd(16))


# ---------------------------------------------------------------------------------------------- PEM
def _pem_body(n=6):
    return "\n".join(rnd(64, _B64) for _ in range(n))


for _label, _cid in (("RSA PRIV" "ATE KEY", "pem-rsa"), ("EC PRIV" "ATE KEY", "pem-ec"),
                     ("OPENSSH PRIV" "ATE KEY", "pem-openssh"), ("PRIV" "ATE KEY", "pem-pkcs8"),
                     ("ENCRYPTED PRIV" "ATE KEY", "pem-encrypted")):
    _b = _pem_body()
    claim(_cid, "PEM", [], "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (_label, _b, _label), _b.split("\n")[2])
_b = _pem_body()
claim("pem-pgp", "PEM", [], "-----BEGIN PGP PRIV" "ATE KEY BLOCK-----\n\n%s\n-----END PGP PRIV" "ATE KEY BLOCK-----\n" % _b,
      _b.split("\n")[2])
_b = _pem_body()
claim("pem-truncated", "PEM", ["head id_rsa"], "$ head -n 4 ~/.ssh/id_rsa\n-----BEGIN OPENSSH PRIV" "ATE KEY-----\n%s"
      % "\n".join(_b.split("\n")[:3]), _b.split("\n")[1])
_b = _pem_body(4)
claim("pem-escaped-newlines", "PEM", ["\\n"], '{"key": "-----BEGIN RSA PRIV' 'ATE KEY-----\\n%s\\n-----END RSA PRIV' 'ATE KEY-----"}'
      % _b.replace("\n", "\\n"), _b.split("\n")[1])
_kd = base64.b64encode(("-----BEGIN RSA PRIV" "ATE KEY-----\n" + _pem_body(4) + "\n-----END RSA PRIV" "ATE KEY-----\n")
                       .encode()).decode()
claim("pem-b64-kubeconfig", "PEM", ["client-key-data"], "users:\n- name: admin\n  user:\n    client-key-data: %s\n" % _kd,
      _kd[40:80])
claim("pem-b64-tls-key", "PEM", ["tls.key"], "apiVersion: v1\nkind: Secret\ntype: kubernetes.io/tls\ndata:\n  tls.key: %s\n" % _kd,
      _kd[40:80])


# ---------------------------------------------------------------------------------------------- DBURL, JWT, HEXSECRET
_dp = mixed(16)
claim("dburl", "DBURL", ["@"], 'engine = create_engine("postgresql://app:%s@db.acme.io:5432/app")\n' % _dp, _dp)  # rameau-scan: allow url-basic-auth -- synthetic test fixture (rc12 generator)
_dp2 = "Pa@" + mixed(14)
claim("dburl-at-in-password", "DBURL", [], "REDIS_URL=redis://default:%s@cache.acme.io:6379/0\n" % _dp2, _dp2)  # rameau-scan: allow url-basic-auth -- synthetic test fixture (rc12 generator)
_jwt = ("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9." + rnd(60, _URLSAFE) + "." + rnd(43, _URLSAFE))
claim("jwt", "JWT", [], 'curl -s https://api.acme.io/v1/me -H "X-Session: %s"\n' % _jwt, _jwt)
for _w in ("api key", "key", "token", "secret", "password", "auth", "bearer", "signature", "hmac", "private key"):
    _h = hexs(64)
    claim("hex-" + _w.replace(" ", "-"), "HEXSECRET", [_w], "provider %s %s\n" % (_w, _h), _h)


# ---------------------------------------------------------------------------------------------- spans that are not examples
# A backticked span in a credential row's "catches" cell that is not itself a standalone example, and why.
NOT_AN_EXAMPLE = {
    "tool_use": "a request SHAPE, generated as the `anthropic_tool_use` context",
    "tool_result": "a request SHAPE, generated as the `tool_result` context",
    "default": "a tool-schema keyword: test_rc7_review6_fixes pins a credential under a schema default",
    "example": "a tool-schema keyword (see `default`)",
    "examples": "a tool-schema keyword (see `default`)",
    "const": "a tool-schema keyword (see `default`)",
}
