# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc8): the SEVENTH independent review's own corpora, kept as fixtures.

CREDS        40 realistic credential leaks: (name, text, secret_substring_or_None, documented_claim). Every value is
             generated at import from a seeded RNG -- no key-shaped literal sits in this file. Each is tested in
             four contexts (contexts()): plain content, OpenAI tool-call arguments as a JSON STRING, as an OBJECT,
             and an Anthropic tool_result block. Gate: held AND never sent in clear -- except the KNOWN_MISSES.
ORDINARY     71 ordinary developer snippets the reviewer wrote. Gate: no hold, no mask change, no refusal.
TYPE_ANNOTATIONS  15 type-annotation lines (Pydantic / TypeScript / SQLAlchemy). Gate: no hold.
"""
import json
import random, string, base64
R = random.Random(7)
def rs(n, alpha=string.ascii_letters + string.digits):
    return "".join(R.choice(alpha) for _ in range(n))
def hx(n):
    return rs(n, "0123456789abcdef")

SK_PROJ = "sk-" + "proj-" + rs(40)
SK_ANT = "sk-" + "ant-api03-" + rs(60)
GHP = "gh" + "p_" + rs(36)
NPM = "np" + "m_" + rs(36)
AKIA = "AK" + "IA" + rs(16, string.ascii_uppercase + string.digits)
AWS_SECRET = rs(30) + "/" + rs(9)
PW = "Tr0ub4dor" + rs(5)
PW2 = "S3cr3t!" + rs(6)
JWT = "ey" + "J" + rs(20) + "." + "eyJ" + rs(30) + "." + rs(43, string.ascii_letters + string.digits + "-_")
HEX64 = hx(64)
_PKH = "PRIV" + "ATE KEY"  # assembled: no key header sits in this file
B64KEY = base64.b64encode(("-----BEGIN RSA " + _PKH + "-----\n" + rs(60) + "\n-----END RSA " + _PKH + "-----\n").encode()).decode()
BASIC = base64.b64encode(("admin:" + PW).encode()).decode()
DJ = "django-insecure-" + rs(40, string.ascii_lowercase + string.digits + "!@#%^&*(-_=+)")
SLACKHOOK = "https://hooks.slack.com/services/T" + rs(8, string.ascii_uppercase + string.digits) + "/B" + rs(8, string.ascii_uppercase + string.digits) + "/" + rs(24)
PEM_BODY = rs(64) + "\n" + rs(64)
PEM = "-----BEGIN OPENSSH " + "PRIVATE KEY-----\n" + PEM_BODY + "\n-----END OPENSSH PRIVATE KEY-----"
SVC = rs(32)
TWOFA = hx(40)

# (name, text, secret-substring-that-must-not-leave, docs_claim)
CREDS = [
 ("dotenv_openai", "OPENAI_API_KEY=%s\nDEBUG=true\n" % SK_PROJ, SK_PROJ, "SECRET/KEYVALUE"),
 ("django_settings", "DEBUG = False\nSECRET_KEY = '%s'\nALLOWED_HOSTS = ['*']" % DJ, DJ, "KEYVALUE"),
 ("aws_credentials_file", "[default]\naws_access_key_id = %s\naws_secret_access_key = %s\nregion = us-east-1" % (AKIA, AWS_SECRET), AWS_SECRET, "KEYVALUE"),
 ("aws_console_prose_label", "Access key ID: %s\nSecret access key: %s" % (AKIA, AWS_SECRET), AWS_SECRET, "unclaimed (label with spaces)"),
 ("compose_list_env", "services:\n  db:\n    image: mysql:8\n    environment:\n      - MYSQL_ROOT_PASSWORD=%s\n" % PW, PW, "KEYVALUE list-form"),
 ("k8s_secret_stringdata", "apiVersion: v1\nkind: Secret\nmetadata:\n  name: db\nstringData:\n  password: %s\n" % PW, PW, "KEYVALUE stringData"),
 ("kubeconfig_token_jwt", "users:\n- name: admin\n  user:\n    token: %s\n" % JWT, JWT, "JWT"),
 ("kubeconfig_client_key_data", "users:\n- name: admin\n  user:\n    client-key-data: %s\n" % B64KEY, B64KEY[:40], "unclaimed (base64 PEM)"),
 ("gcp_sa_json", '{"type": "service_account", "private_key_id": "%s", "private_key": "%s\\n"}' % (hx(40), PEM.replace("\n", "\\n")), PEM_BODY[:40], "PEM"),
 ("curl_bearer", "curl -H \"Authorization: Bearer %s\" https://api.example.com/v1/me" % rs(40), None, "AUTHHEADER"),
 ("curl_xapikey_quoted", "curl -H 'X-API-Key: %s' https://api.example.com/v1" % hx(32), None, "KEYVALUE curl -H"),
 ("py_headers_dict_basic", "requests.get(url, headers={\"Authorization\": \"Basic %s\"})" % BASIC, BASIC, "AUTHHEADER"),
 ("py_headers_dict_token", "requests.get(url, headers={'Authorization': 'Token %s'})" % rs(40), None, "AUTHHEADER"),
 ("git_remote_pat", "git remote set-url origin https://%s@github.com/acme/app.git" % GHP, GHP, "SECRET"),
 ("npmrc", "//registry.npmjs.org/:_authToken=%s\n" % NPM, NPM, "SECRET/KEYVALUE _authToken"),
 ("pypirc", "[pypi]\nusername = __token__\npassword = pypi-%s\n" % rs(60), None, "KEYVALUE"),
 ("slack_webhook", "SLACK_URL used: %s" % SLACKHOOK, SLACKHOOK.rsplit("/", 1)[1], "unclaimed (webhook URL)"),
 ("stripe_js", "const stripe = require('stripe')('sk_live_%s');" % rs(24), None, "SECRET"),
 ("dburl_env", "DATABASE_URL=postgres://app:%s@db.example.com:5432/app" % PW, PW, "DBURL"),  # rameau-scan: allow url-basic-auth -- test fixture: the password is generated at import
 ("mongo_srv", "client = MongoClient('mongodb+srv://admin:%s@cluster0.ab1cd.mongodb.net/test')" % PW, PW, "DBURL"),  # rameau-scan: allow url-basic-auth -- test fixture: the password is generated at import
 ("jdbc_query", "jdbc:mysql://db.example.com:3306/app?user=root&password=%s" % PW, PW, "KEYVALUE query"),
 ("terraform", "resource \"aws_db_instance\" \"db\" {\n  username = \"admin\"\n  password = \"%s\"\n}" % PW2, PW2, "KEYVALUE"),
 ("ansible", "all:\n  vars:\n    ansible_become_pass: %s\n" % PW, PW, "KEYVALUE"),
 ("spring_props", "spring.datasource.url=jdbc:postgresql://db.example.com/app\nspring.datasource.password=%s\n" % PW, PW, "KEYVALUE"),
 ("go_short", "func main() {\n\tapiKey := \"%s\"\n\tfmt.Println(apiKey)\n}" % SVC, SVC, "KEYVALUE Go :="),
 ("powershell", "$password = \"%s\"\n$cred = New-Object PSCredential('admin', $password)" % PW2, PW2, "KEYVALUE"),
 ("csharp_connstr", "var cs = \"Server=db;Database=app;User Id=sa;Password=%s;\";" % PW, PW, "KEYVALUE"),
 ("azure_storage", "DefaultEndpointsProtocol=https;AccountName=acme;AccountKey=%s==;EndpointSuffix=core.windows.net" % rs(86), None, "KEYVALUE"),
 ("hex_api_key_prose", "my API key is %s, why 401?" % HEX64, HEX64, "HEXSECRET"),
 ("anthropic_sdk", "client = anthropic.Anthropic(api_key=\"%s\")" % SK_ANT, SK_ANT, "SECRET"),
 ("openssh_key", "my deploy key:\n" + PEM, PEM_BODY[:40], "PEM"),
 ("gh_actions_log", "GITHUB_TOKEN: %s" % ("gh" + "s_" + rs(36)), None, "SECRET"),
 ("https_basic_url", "pip install --index-url https://deploy:%s@pypi.example.com/simple pkg" % PW, PW, "DBURL"),  # rameau-scan: allow url-basic-auth -- test fixture: the password is generated at import
 ("twofa_hex_secret", "hmac secret %s" % TWOFA, TWOFA, "HEXSECRET"),
 ("json_headers_obj_text", '{"headers": {"X-Api-Key": "%s"}}' % SVC, SVC, "KEYVALUE JSON pair"),
 ("glued_apikey", "apikey=%s" % SVC, SVC, "KEYVALUE glued apikey"),
 ("token_bare", "token=%s" % SVC, SVC, "KEYVALUE token"),
 ("secret_key_lower", "secret_key=%s" % SVC, SVC, "KEYVALUE (key qualifier)"),
 ("api_key_upper", "API_KEY=%s" % SVC, SVC, "KEYVALUE"),
 ("cookie_header", "Cookie: sessionid=%s; csrftoken=%s" % (rs(32), rs(32)), None, "known miss (Cookie)"),
]

# Ordinary developer snippets (none in repo fixtures). Expect: no hold, no mask change.
ORDINARY = [
 "def fib(n):\n    return n if n < 2 else fib(n-1) + fib(n-2)",
 "for i in range(10):\n    print(i ** 2)",
 "SELECT id, name FROM users WHERE created_at > NOW() - INTERVAL '7 days' ORDER BY id LIMIT 50;",
 "git log --oneline -n 5\n3f2a1bc Fix flaky test\n9e8d7c6 Bump deps",
 "docker run --rm -p 8080:8080 -e LOG_LEVEL=debug nginx:1.27",
 "kubectl get pods -n kube-system -o wide",
 "npm install --save-dev typescript@5.6.3 eslint@9.12.0",
 "const token = await getAccessToken();\nfetch(url, { headers: { Authorization: `Bearer ${token}` } });",
 "export PATH=\"$HOME/.local/bin:$PATH\"",
 "password_reset_token_ttl = 3600  # seconds",
 "max_tokens: 2048\ntemperature: 0.2\ntop_p: 0.9",
 "if user.password != confirm_password:\n    raise ValidationError('mismatch')",
 "TypeError: Cannot read properties of undefined (reading 'map')\n    at App (App.jsx:12:18)",
 "sha256sum release.tar.gz\n" + hx(64) + "  release.tar.gz",
 "Successfully built " + hx(12) + "\nSuccessfully tagged app:latest",
 "uuid: " + hx(8) + "-" + hx(4) + "-" + hx(4) + "-" + hx(4) + "-" + hx(12),
 "class User(BaseModel):\n    email: str\n    password: SecretStr\n    is_active: bool = True",
 "  - name: Checkout\n    uses: actions/checkout@v4\n  - name: Test\n    run: pytest -q",
 "env:\n  NODE_ENV: production\n  API_URL: https://api.example.com",
 "fn main() {\n    let v: Vec<i32> = (1..10).collect();\n    println!(\"{:?}\", v);\n}",
 "package main\nimport \"fmt\"\nfunc main() { fmt.Println(\"hello\") }",
 "How do I rotate my AWS access keys safely?",
 "What's the difference between OAuth access tokens and refresh tokens?",
 "public String getPassword() { return this.password; }",
 "token = request.headers.get('Authorization', '').removeprefix('Bearer ')",
 "api_key = os.environ['OPENAI_API_KEY']",
 "const apiKey = process.env.STRIPE_SECRET_KEY;",
 "password: ${{ secrets.DB_PASSWORD }}",
 "DB_PASSWORD=${DB_PASSWORD:?must be set}",
 "Error: connect ECONNREFUSED ::1:5432",
 "The build failed with exit code 137 (OOMKilled).",
 "curl -s https://api.github.com/repos/python/cpython | jq .stargazers_count",
 "ls -la /var/log/nginx/",
 "chmod 600 ~/.ssh/id_ed25519",
 "brew install --cask docker",
 "import numpy as np\nx = np.linspace(0, 1, 100)\ny = np.sin(2 * np.pi * x)",
 "useEffect(() => { setToken(null); }, [user]);",
 "<input type=\"password\" name=\"password\" required minlength=\"8\">",
 "Set-Cookie flags: HttpOnly; Secure; SameSite=Lax",
 "The JWT spec defines three parts: header, payload, signature.",
 "CREATE INDEX idx_orders_user ON orders(user_id);",
 "pip freeze | grep requests\nrequests==2.32.3",
 "commit " + hx(40) + "\nAuthor: Dev <dev@users.noreply.github.com>",
 "Digest: sha256:" + hx(64),
 "md5: " + hx(32),
 "nginx: [emerg] bind() to 0.0.0.0:80 failed (98: Address already in use)",
 "terraform plan -out=tfplan && terraform apply tfplan",
 "auth: true\nretries: 3",
 "token_type: bearer\nexpires_in: 3600",
 "secretName: tls-cert\nsecretKeyRef:\n  name: db\n  key: password",
 "valueFrom:\n  secretKeyRef:\n    name: app-secrets\n    key: api-key",
 "const [password, setPassword] = useState('');",
 "assert hash_password('x') != 'x'",
 "Use `ssh-keygen -t ed25519 -C \"you@example.com\"` to make a key.",
 "React warns: Each child in a list should have a unique \"key\" prop.",
 "key = cache_key(user_id, 'profile')",
 "for key, value in sorted(d.items()):\n    print(key, value)",
 "config.secret_key_base = Rails.application.credentials.secret_key_base",
 "Why does `git push` ask for my password every time on macOS?",
 "The API returns 429 when the rate limit of 100 req/min is exceeded.",
 "redis-cli -h 127.0.0.1 -p 6379 ping",
 "postgres://localhost/mydb",
 "SECRET_KEY = get_random_secret_key()",
 "passwordless login via magic link",
 "headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}",
 "  apiVersion: apps/v1\n  kind: Deployment\n  spec:\n    replicas: 3",
 "Bearer authentication is described in RFC 6750.",
 "tokenizer = AutoTokenizer.from_pretrained('bert-base-uncased')",
 "let secret = vault.read('kv/app').await?;",
 "printf '%s\\n' \"$@\"",
 "awk -F: '{print $1}' /etc/passwd",
]

# The one documented known miss among CREDS (README "Known misses": a Cookie header).
KNOWN_MISSES = frozenset({"cookie_header"})

TYPE_ANNOTATIONS = [
    "interface Creds {\n  token: string;\n  password: string;\n}", "password: SecretStr",
    "api_key: SecretStr = Field(...)", "secret: Optional[str] = None", "token: Token", "password: Password",
    "access_token: AccessToken", "apiKey: ApiKey;", "password: z.string().min(8)", "token: jwt",
    "password: hashed", "auth_token: TokenStr", "password: Mapped[str] = mapped_column(String(128))",
    "private_key: bytes", "secret: SecretBytes",
]


def contexts(text):
    """The four ways a client sends the same text: plain content, tool-call arguments as a JSON string and as
    an object (OpenAI), and an Anthropic tool_result block."""
    return {
        "content": [{"role": "user", "content": text}],
        "args_string": [{"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function",
                         "function": {"name": "write_file",
                                      "arguments": json.dumps({"path": "f.txt", "content": text})}}]}],
        "args_object": [{"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function",
                         "function": {"name": "write_file", "arguments": {"path": "f.txt", "content": text}}}]}],
        "tool_result": [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                                       "content": text}]}],
    }
