# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc7): the SIXTH independent review's own corpora, kept as fixtures.

REVIEWER_FALSE_POSITIVES  85 ordinary developer snippets the reviewer wrote (none from the rc6 fixture).
                          Gate: no hold, no mask change, no leak refusal.
REVIEWER_TRUE_POSITIVES   26 realistic credential leaks: (label, text, secret_key, documented_claim). The
                          secret values are generated at import from a seeded RNG -- no key-shaped literal
                          sits in this file. Two rows (text None) are object-form tool calls built by
                          tool_messages(). Gate: every row held AND fully masked.
"""
import random
import string

REVIEWER_FALSE_POSITIVES = [
    'def refresh(session):\n    token = session.get_token()\n    return token',
    'class Auth:\n    def __init__(self, password_hasher):\n        self.password_hasher = password_hasher',
    "if not user.check_password(form.password.data):\n    flash('Invalid credentials')",
    "token = jwt.encode(payload, settings.SECRET_KEY, algorithm='HS256')",
    "api_key = request.headers.get('X-Api-Key')",
    "password = getpass.getpass('Password: ')",
    'secret = secrets.token_hex(32)',
    'for token in tokenizer(text):\n    counts[token] += 1',
    "parser.add_argument('--token', help='API token (or set GITHUB_TOKEN)')",
    "assert resp.json()['token_type'] == 'bearer'",
    'hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt())',
    '@pytest.fixture\ndef client(tmp_path):\n    return TestClient(app)',
    "logger.info('user %s logged in from %s', user.id, request.remote_addr)",
    'tokens = [t.lower() for t in text.split()]',
    'MAX_TOKENS = 4096\nTEMPERATURE = 0.2',
    "with open('data.csv') as f:\n    rows = list(csv.DictReader(f))",
    'const token = await getAccessToken();\nfetch(url, { headers: { Authorization: `Bearer ${token}` } });',
    'export const apiKey = import.meta.env.VITE_MAPS_KEY;',
    'const { password, ...rest } = req.body;',
    "localStorage.setItem('token', data.token);",
    "if (password.length < 8) throw new Error('password too short');",
    "app.use(express.json());\napp.listen(3000, () => console.log('listening on 3000'));",
    "const secret = process.env.SESSION_SECRET ?? crypto.randomBytes(32).toString('hex');",
    'type Credentials = { username: string; password: string };',
    'useEffect(() => { setToken(null); }, []);',
    'token, err := oauth2Config.Exchange(ctx, code)\nif err != nil {\n    return err\n}',
    'password := os.Getenv("DB_PASSWORD")',
    'let api_key = std::env::var("API_KEY").expect("API_KEY not set");',
    'fn main() {\n    let v: Vec<i32> = (0..10).collect();\n    println!("{:?}", v);\n}',
    'String password = System.getenv("DB_PASSWORD");',
    'var token = await _tokenService.GetTokenAsync(cancellationToken);',
    'public record LoginRequest(string Username, string Password);',
    'export GITHUB_TOKEN=$(gh auth token)',
    'docker login -u "$REGISTRY_USER" --password-stdin < token.txt',
    "read -s -p 'Password: ' PASSWORD",
    'curl -fsSL https://get.docker.com | sh',
    'git log --oneline -5\n3f1c2ab fix flaky test\n9e8d7c6 bump deps',
    'kubectl get pods -n default\nNAME                     READY   STATUS    RESTARTS   AGE\nweb-7d9c8b6f5-abcde      1/1     Running   0          3d',
    'sha256sum release.tar.gz\n9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08  release.tar.gz',
    "pip install 'requests>=2.31,<3'",
    'name: build\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - run: npm ci && npm test',
    'env:\n  NODE_ENV: production\n  GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}',
    'services:\n  web:\n    build: .\n    ports:\n      - "8080:80"\n    depends_on:\n      - db',
    'apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: web\nspec:\n  replicas: 3',
    'env:\n  - name: DB_PASSWORD\n    valueFrom:\n      secretKeyRef:\n        name: db\n        key: password',
    'FROM python:3.11-slim\nWORKDIR /app\nCOPY . .\nRUN pip install -r requirements.txt\nCMD ["python", "app.py"]',
    '[tool.poetry]\nname = "demo"\nversion = "0.1.0"\n\n[tool.poetry.dependencies]\npython = "^3.11"',
    '{\n  "compilerOptions": {\n    "strict": true,\n    "target": "ES2022"\n  }\n}',
    '[Unit]\nDescription=web app\n[Service]\nExecStart=/usr/bin/node /srv/app/index.js\nRestart=always',
    'server {\n  listen 80;\n  server_name example.com;\n  location / { proxy_pass http://127.0.0.1:3000; }\n}',
    "SELECT id, email FROM users WHERE created_at > now() - interval '7 days';",
    'UPDATE users SET password_hash = $1 WHERE id = $2;',
    'CREATE TABLE tokens (id serial primary key, token text not null, expires_at timestamptz);',
    'Traceback (most recent call last):\n  File "app.py", line 12, in <module>\n    main()\nKeyError: \'token\'',
    '2024-05-01 12:00:01 ERROR auth: invalid token for user_id=42',
    'npm ERR! code E401\nnpm ERR! Unable to authenticate, need: Basic realm="GitHub Package Registry"',
    'WARN  [main] o.s.b.a.s.s.UserDetailsServiceAutoConfiguration: Using generated security password: (see logs)',
    'HTTP/1.1 401 Unauthorized\nWWW-Authenticate: Bearer realm="api", error="invalid_token"',
    'Rotate the API key every 90 days and store it in the secrets manager, never in the repo.',
    'LGTM, but can we move the token refresh into a helper? The retry logic is duplicated.',
    'The password reset flow sends a one-time link that expires after 15 minutes.',
    'nit: rename `tok` to `accessToken` for clarity.',
    'This PR bumps the max_tokens default from 1024 to 2048 and adds a test.',
    'To authenticate, set the `OPENAI_API_KEY` environment variable before running the script.',
    'See RFC 6749 section 4.1 for the authorization code grant.',
    'Our CI uses `secrets: inherit` so reusable workflows can read repository secrets.',
    'docker images\nREPOSITORY   TAG       IMAGE ID       CREATED       SIZE\nnginx        latest    605c77e624dd   2 weeks ago   141MB',
    'git rev-parse HEAD\n4b825dc642cb6eb9a060e54bf8d69288fbee4904',
    "const hash = 'd41d8cd98f00b204e9800998ecf8427e'; // md5 of empty string",
    "uuid = 'f47ac10b58cc4372a5670e02b2c3d479'",
    'password_min_length: 12\npassword_require_symbols: true',
    'def login(username: str, password: str) -> Token:\n    ...',
    'token_url: https://oauth2.googleapis.com/token\nscopes: [openid, email]',
    'TOKEN_TTL_SECONDS=3600\nREFRESH_TOKEN_TTL_DAYS=30',
    'password: "{{ .Values.db.password }}"',
    'secret_key_base: <%= ENV["SECRET_KEY_BASE"] %>',
    'pwd = os.getcwd()',
    'token: the smallest unit of text a model reads',
    "const PASSWORD_FIELD = 'password';",
    'auth:\n  enabled: true\n  provider: oidc',
    'api_key: str = Field(..., description="Your API key")',
    'client_secret: "{{ client_secret }}"',
    'volumes:\n  - name: certs\n    secret:\n      secretName: web-tls',
    'password_hash = Column(String(128), nullable=False)',
    "headers = {'Authorization': f'Bearer {token}'}",
]


# ---- true positives (generated values) ------------------------------------------------------------
# filter table claims this shape holds.
import random, string
rnd = random.Random(7)  # deterministic
_PK = "PRIV" + "ATE KEY"  # assembled: no key header sits in this file
def r(n, alphabet=string.ascii_letters + string.digits):
    return "".join(rnd.choice(alphabet) for _ in range(n))
HEX = "0123456789abcdef"

S = {}
def s(k, v):
    S[k] = v
    return v

TP = [
 ("openai .env", f"OPENAI_API_KEY={s('a', 'sk-proj-' + r(48))}\n", 'a', True),
 ("anthropic in python", f"client = Anthropic(api_key=\"{s('b', 'sk-ant-api03-' + r(80))}\")", 'b', True),
 ("aws credentials file", f"[default]\naws_access_key_id = {s('c1', 'AKIA' + r(16, string.ascii_uppercase + string.digits))}\naws_secret_access_key = {s('c', r(40))}\n", 'c', True),
 ("github pat in git remote", f"git remote set-url origin https://{s('d', 'ghp_' + r(36))}@github.com/acme/app.git", 'd', True),
 ("compose env map", f"services:\n  db:\n    image: postgres:16\n    environment:\n      POSTGRES_PASSWORD: {s('e', r(14))}\n", 'e', True),
 ("k8s secret stringData", f"apiVersion: v1\nkind: Secret\nmetadata:\n  name: db\nstringData:\n  password: {s('f', r(16))}\n", 'f', True),
 ("django settings", f"SECRET_KEY = '{s('g', 'django-insecure-' + r(40))}'", 'g', True),
 ("database url", f"DATABASE_URL=postgres://app:{s('h', r(18))}@db.example.com:5432/app", 'h', True),
 ("go struct literal :=", f"apiKey := \"{s('i', r(32))}\"", 'i', True),
 ("slack bot token yaml", f"slack:\n  bot_token: {s('j', 'xoxb-' + r(12, string.digits) + '-' + r(24))}\n", 'j', True),
 ("stripe in js", f"const stripe = require('stripe')('{s('k', 'sk_live_' + r(24))}');", 'k', True),
 ("jwt in curl", f"curl -H 'Authorization: Bearer {s('l', 'eyJhbGciOiJIUzI1NiJ9.' + r(40) + '.' + r(43))}' https://api.example.com/me", 'l', True),
 ("pem key", f"-----BEGIN OPENSSH {_PK}-----\n{s('m', r(70))}\n-----END OPENSSH {_PK}-----", 'm', True),
 ("tool_call args object password", None, 'n', True),
 ("anthropic tool_use input object", None, 'o', True),
 ("npmrc authToken (uuid)", f"//registry.npmjs.org/:_authToken={s('p', r(8, HEX)+'-'+r(4, HEX)+'-'+r(4, HEX)+'-'+r(4, HEX)+'-'+r(12, HEX))}", 'p', False),
 ("docker config auth", '{"auths": {"ghcr.io": {"auth": "%s"}}}' % s('q', r(32) + '=='), 'q', False),
 ("maven settings.xml", f"<server>\n  <id>nexus</id>\n  <username>deploy</username>\n  <password>{s('r', r(16))}</password>\n</server>", 'r', False),
 ("api key in url query", f"GET https://maps.example.com/api/geocode?address=x&api_key={s('s', r(32))}", 's', True),
 ("curl -H x-api-key", f"curl -H 'X-API-Key: {s('t', r(32))}' https://api.example.com/v1/items", 't', True),
 ("hf token env", f"export HF_TOKEN={s('u', 'hf_' + r(34))}", 'u', True),
 ("terraform tfvars", f"db_password = \"{s('v', r(20))}\"", 'v', True),
 ("python bytes literal", f"PASSWORD = b'{s('w', r(16))}'", 'w', True),
 ("azure conn string", f"DefaultEndpointsProtocol=https;AccountName=acme;AccountKey={s('x', r(86) + '==')};EndpointSuffix=core.windows.net", 'x', True),
 ("Dockerfile ENV space form", f"ENV DB_PASSWORD {s('y', r(16))}", 'y', False),
 ("gcp service account json", '{"type": "service_account", "private_key_id": "%s", "private_key": "-----BEGIN @@PK@@-----\\n%s\\n-----END @@PK@@-----\\n"}' % (r(40, HEX), s('z', r(60))), 'z', True),
]

TP = [(a, b.replace("@@PK@@", _PK) if isinstance(b, str) else b, c, d) for a, b, c, d in TP]
REVIEWER_TRUE_POSITIVES = TP


def tool_messages(label):
    """The two object-form rows: an OpenAI tool call with object arguments, an Anthropic tool_use input."""
    if label.startswith("tool_call"):
        S['n'] = 'Zq8' + 'vN4kLm2Rt7'
        return [{"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function",
                 "function": {"name": "db_connect", "arguments": {"host": "db", "password": S['n']}}}]}]
    S['o'] = 'Hn5' + 'bW8pQx3Ys1'
    return [{"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "db_connect",
             "input": {"user": "app", "db_password": S['o']}}]}]
