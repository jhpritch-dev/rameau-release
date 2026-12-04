# SPDX-License-Identifier: Apache-2.0
"""v1.1.0 (rc9): the EIGHTH independent review's own corpora, kept as fixtures.

LEAKS     67 realistic leaks: (label, claimed_by_docs, text, secret_substring). Every value is generated at import
          from a seeded RNG -- no key-shaped literal sits in this file. Each is tested in six contexts (contexts()):
          plain content, content parts, tool-call arguments as a JSON string and as an object, an Anthropic
          tool_result block, and a role:tool message whose content is JSON. Gate for a CLAIMED row: held in every
          context, and never sent in clear. Unclaimed rows are reported; the misses among them are pinned.
ORDINARY  79 ordinary developer snippets the reviewer wrote. Gate: no hold, no mask change, no refusal.
"""
import base64
import json
import random
import string

_RNG = random.Random(8)


def _rs(n, alpha=string.ascii_letters + string.digits):
    return "".join(_RNG.choice(alpha) for _ in range(n))


R = _rs(32)
H = _rs(64, "0123456789abcdef")
PW = "Tr0ub4" + "dor&" + _rs(3)
PW2 = "hunter" + "2" + _rs(2)
_PKH = "PRIV" + "ATE KEY"
PEMLINE = "MII" + _rs(61, string.ascii_letters + string.digits + "+/")
pem = ("-----BEGIN RSA " + _PKH + "-----\n" + PEMLINE + "\n" + _rs(64, string.ascii_letters + string.digits + "+/")
       + "\n-----END RSA " + _PKH + "-----")
b64pem = base64.b64encode(("-----BEGIN EC " + _PKH + "-----\n" + _rs(64) + "\n-----END EC " + _PKH
                           + "-----\n").encode()).decode()
CERTB64 = base64.b64encode(b"-----BEGIN CERTIFICATE-----\nMIIC").decode()
jwt = "ey" + "J" + _rs(30) + "." + "ey" + "J" + _rs(40) + "." + _rs(43, string.ascii_letters + string.digits + "-_")
gh = "gh" + "p_" + _rs(36)
ant = "sk-" + "ant-api03-" + R + _rs(12)
oa = "sk-" + "proj-" + R + _rs(4)
aws_id = "AK" + "IA" + _rs(16, string.ascii_uppercase + string.digits)
aws_sec = _rs(20) + "/" + _rs(9) + "/" + _rs(9)
slack = "xo" + "xb-" + _rs(10, string.digits) + "-" + _rs(13, string.digits) + "-" + _rs(24)
hook = "https://hooks." + "slack.com/services/T" + _rs(8, string.ascii_uppercase + string.digits) + "/B" + _rs(9, string.ascii_uppercase + string.digits) + "/" + _rs(24)
stripe = "sk_" + "live_" + _rs(24)
BASIC = base64.b64encode(("admin:" + PW).encode()).decode()
GKEY = "AI" + "za" + "SyD" + _rs(32)

LEAKS = [
 # ---- claimed rows, realistic contexts ----
 ("env file multi-line", True, "# .env\nNODE_ENV=production\nPORT=3000\nDATABASE_HOST=db\nDB_PASSWORD=" + PW + "\nREDIS_URL=redis://cache:6379\n", PW),
 ("env OPENAI_API_KEY", True, "APP=web\nOPENAI_API_KEY=" + oa + "\nLOG_LEVEL=debug", oa),
 ("python settings", True, "DATABASES = {\n    'default': {\n        'ENGINE': 'django.db.backends.postgresql',\n        'NAME': 'shop',\n        'USER': 'shop',\n        'PASSWORD': '" + PW + "',\n    }\n}", PW),
 ("python SECRET_KEY", True, "DEBUG = False\nSECRET_KEY = 'django-insecure-" + R + "'\nALLOWED_HOSTS = ['*']", R),
 ("js config camel", True, "export default {\n  clientId: 'web-app',\n  clientSecret: '" + R + "',\n  redirectUri: '/cb',\n};", R),
 ("ts const", True, "const apiKey = \"" + R + "\";\nfetch(url, { headers: { 'x-api-key': apiKey } });", R),
 ("go :=", True, "func main() {\n\tdbPassword := \"" + PW + "\"\n\tconnect(dbPassword)\n}", PW),
 ("yaml compose env", True, "services:\n  db:\n    image: postgres:16\n    environment:\n      POSTGRES_USER: app\n      POSTGRES_PASSWORD: " + PW2 + "\n", PW2),
 ("yaml compose list", True, "services:\n  db:\n    environment:\n      - POSTGRES_PASSWORD=" + PW2 + "\n      - POSTGRES_DB=app\n", PW2),
 ("k8s secret stringData", True, "apiVersion: v1\nkind: Secret\nmetadata:\n  name: db\nstringData:\n  username: app\n  password: \"" + PW + "\"\n", PW),
 ("Dockerfile ENV space", True, "FROM python:3.12-slim\nENV API_TOKEN " + R + "\nCMD [\"python\",\"app.py\"]", R),
 ("Dockerfile ENV =", True, "FROM node:20\nENV NPM_TOKEN=" + R + "\nRUN npm ci", R),
 ("shell export", True, "#!/bin/sh\nexport AWS_SECRET_ACCESS_KEY=" + aws_sec + "\naws s3 ls", aws_sec),
 ("mysql --password", True, "mysqldump --user=root --password='" + PW + "' shop > dump.sql", PW),
 ("cli --token=", True, "vault login --token=" + R + " -address=https://vault", R),
 ("php array =>", True, "<?php\nreturn [\n    'host' => 'db',\n    'password' => '" + PW + "',\n];", PW),
 ("ruby hash", True, "config = { username: 'app', 'password' => \"" + PW + "\" }", PW),
 ("php define", True, "<?php\ndefine('DB_PASSWORD', '" + PW + "');\ndefine('DB_HOST', 'db');", PW),
 ("authorization header curl", True, "curl -s https://api.github.com/user \\\n  -H 'Authorization: Bearer " + R + "' \\\n  -H 'Accept: application/json'", R),
 ("authorization dict python", True, "resp = requests.get(url, headers={'Authorization': 'Token " + R + "'})", R),
 ("authorization subscript", True, "headers[\"Authorization\"] = \"Basic " + base64.b64encode(b"admin:" + PW.encode()).decode() + "\"", base64.b64encode(b"admin:" + PW.encode()).decode()),
 ("go Header.Set", True, "req.Header.Set(\"Authorization\", \"Bearer " + R + "\")", R),
 ("http raw request", True, "GET /v1/items HTTP/1.1\nHost: api.acme.io\nAuthorization: Basic " + BASIC + "\nAccept: */*", BASIC),
 ("pem in md fence", True, "Here is my key, why does ssh reject it?\n```\n" + pem + "\n```", PEMLINE),
 ("kubeconfig client-key-data", True, "users:\n- name: admin\n  user:\n    client-certificate-data: " + CERTB64 + "\n    client-key-data: " + b64pem + "\n", b64pem),
 ("dburl in python", True, "engine = create_engine(\"postgresql+psycopg2://shop:" + PW2 + "@db.prod:5432/shop\")", PW2),
 ("dburl mongodb srv", True, "MONGO_URI=mongodb+srv://admin:" + PW2 + "@cluster0.ab1cd.mongodb.net/test", PW2),
 ("jwt in log", True, "2026-11-30T10:00:01Z INFO auth ok token=" + jwt + " user=42", jwt),
 ("jwt bare in json", True, "{\"id_token\": \"" + jwt + "\", \"expires_in\": 3600}", jwt),
 ("github pat in git remote", True, "git remote set-url origin https://" + gh + "@github.com/acme/app.git", gh),
 ("anthropic key in python", True, "client = anthropic.Anthropic(api_key=\"" + ant + "\")", ant),
 ("aws id+secret credentials file", True, "[default]\naws_access_key_id = " + aws_id + "\naws_secret_access_key = " + aws_sec + "\nregion = us-east-1", aws_sec),
 ("aws console label", True, "Access key ID: " + aws_id + "\nSecret access key: " + aws_sec, aws_sec),
 ("slack bot token", True, "SLACK_BOT=" + slack, slack),
 ("slack webhook in js", True, "await fetch('" + hook + "', { method: 'POST', body })", hook.split('/services/')[1]),
 ("stripe in ruby", True, "Stripe.api_key = '" + stripe + "'", stripe),
 ("hex token with word", True, "webhook signing secret " + H, H),
 ("hex api key json", True, "{\"service\":\"x\",\"apiKey\":\"" + H + "\"}", H),
 ("npmrc _authToken", True, "registry=https://registry.npmjs.org/\n//registry.npmjs.org/:_authToken=" + R + "\n", R),
 ("netrc", True, "machine api.heroku.com\n  login me@acme.io\n  password " + R + "\n", R),
 ("docker config auth", True, "{\"auths\":{\"ghcr.io\":{\"auth\":\"" + base64.b64encode(b"bob:" + R.encode()).decode() + "\"}}}", base64.b64encode(b"bob:" + R.encode()).decode()),
 ("xml settings", True, "<server>\n  <id>nexus</id>\n  <username>deploy</username>\n  <password>" + PW + "</password>\n</server>", PW),
 ("sql identified by", True, "CREATE USER 'app'@'%' IDENTIFIED BY '" + PW + "';", PW),
 ("query param", True, "GET https://maps.acme.io/v1/geo?q=paris&api_key=" + R + "&fmt=json", R),
 ("curl -u", True, "curl " + "-u deploy:" + PW2 + " https://ci.acme.io/api/json", PW2),
 ("x-api-key header", True, "curl -H 'X-API-Key: " + R + "' https://api.acme.io", R),
 ("short password", True, "mysql config: password=admin", "admin"),
 ("passphrase multiword", True, "ssh_passphrase: correct horse battery staple", "correct horse battery staple"),
 ("escaped json in string", True, "log: {\\\"user\\\": \\\"bob\\\", \\\"password\\\": \\\"" + PW2 + "\\\"}", PW2),
 ("toml", True, "[database]\nuser = \"app\"\npassword = \"" + PW + "\"\n", PW),
 ("ini", True, "[smtp]\nhost = mail\nsmtp_password = " + PW2 + "\n", PW2),
 ("java properties", True, "spring.datasource.url=jdbc:postgresql://db:5432/app\nspring.datasource.password=" + PW2 + "\n", PW2),
 ("terraform tfvars", True, "db_password = \"" + PW + "\"\nregion = \"eu-west-1\"", PW),
 ("github actions env literal", True, "env:\n  SONAR_TOKEN: " + R + "\n", R),
 ("powershell $env", True, "$env:GITHUB_TOKEN = \"" + gh + "\"", gh),
 ("C# connection string", True, "\"ConnectionStrings\": { \"Default\": \"Server=db;Database=app;User Id=sa;Password=" + PW2 + ";\" }", PW2),
 ("rust literal", True, "let api_token = \"" + R + "\";", R),
 ("JSON .netrc-free bearer", True, "{\"headers\": {\"Authorization\": \"Bearer " + R + "\"}}", R),
 ("pgpass glued", True, "PGPASSWORD=" + PW2 + " psql -h db -U app", PW2),
 ("google api key", True, "const key = '" + GKEY + "';", GKEY),
 # ---- unclaimed / edge (may miss; doc check) ----
 ("ADO connection string Password=", False, "Server=tcp:db,1433;Initial Catalog=app;User ID=sa;Password=" + PW2 + ";Encrypt=True", PW2),
 ("redis-cli -a", False, "redis-cli -h cache -a " + R + " ping", R),
 ("pip index url with token", False, "pip install --index-url https://__token__:" + R + "@pypi.acme.io/simple pkg", R),
 ("azure storage conn", False, "DefaultEndpointsProtocol=https;AccountName=acme;AccountKey=" + base64.b64encode(R.encode() * 2).decode() + ";EndpointSuffix=core.windows.net", base64.b64encode(R.encode() * 2).decode()),
 ("sendgrid key", False, "SG." + R[:22] + "." + R + "Ab12Cd34Ef56", "SG." + R[:22]),
 ("htpasswd style bcrypt", False, "admin:$2y$10$" + R + "abcdEFGHijklmnoPQRSTuv", R),
 ("gcp service account private_key json", True, "{\"type\": \"service_account\", \"project_id\": \"p\", \"private_key_id\": \"" + H[:40] + "\", \"private_key\": \"" + pem.replace("RSA ", "").replace("\n", "\\n") + "\\n\"}", PEMLINE),
]

ORDINARY = [
 "def tokenize(text: str) -> list[str]:\n    return [t for t in text.split() if t]",
 "for i, token in enumerate(tokens):\n    if token.kind == 'IDENT':\n        names.append(token.value)",
 "const [password, setPassword] = useState('');\n<input type=\"password\" value={password} onChange={e => setPassword(e.target.value)} />",
 "if (!user.passwordHash) throw new Error('missing hash');",
 "SELECT id, email_verified, password_reset_at FROM users WHERE id = $1;",
 "ALTER TABLE accounts ADD COLUMN api_key_last4 CHAR(4);",
 "password_min_length = 12\npassword_require_symbol = true",
 "The JWT spec (RFC 7519) defines three parts: header, payload and signature.",
 "git log --oneline -3\n4b825dc fix: handle empty token list\n1e2f3a4 docs: explain secret rotation\n9c0d1e2 chore: bump deps",
 "docker run -d -p 8080:80 --name web nginx:1.27-alpine",
 "kubectl get secrets -n prod\nNAME                  TYPE                                  DATA   AGE\ndb-creds              Opaque                                2      14d",
 "npm install jsonwebtoken@9.0.2 bcrypt@5.1.1",
 "pip install 'cryptography>=42.0.0' 'pyjwt[crypto]==2.8.0'",
 "auth:\n  provider: oidc\n  issuer: https://accounts.google.com\n  scopes: [openid, email]",
 "spring:\n  security:\n    oauth2:\n      client:\n        registration:\n          github:\n            client-id: ${GITHUB_CLIENT_ID}\n            client-secret: ${GITHUB_CLIENT_SECRET}",
 "export TOKEN=$(gcloud auth print-access-token)",
 "curl -H \"Authorization: Bearer $TOKEN\" https://api.github.com/user",  # rameau-scan: allow -- reviewer snippet: a shell variable, not a token
 "headers = {'Authorization': f'Bearer {self.token}'}",
 "const token = req.headers.authorization?.split(' ')[1];",
 "token, err := jwt.Parse(raw, keyFunc)\nif err != nil { return err }",
 "let secret = std::env::var(\"APP_SECRET\").expect(\"APP_SECRET not set\");",
 "password = getpass.getpass('Password: ')",
 "api_key = os.getenv('WEATHER_API_KEY')\nif not api_key:\n    sys.exit('set WEATHER_API_KEY')",
 "sha1sum release.tar.gz\n2fd4e1c67a2d28fced849ee1bb76e7391b93eb12  release.tar.gz",
 "commit 3a7bd3e2360a3d29eea436fcfb7e44c735d117c4\nAuthor: CI Bot <ci@example.com>\nDate:   Mon Nov 30 10:00:00 2026",
 "Successfully built 7d9495d03763\nSuccessfully tagged app:latest",
 "ETag: \"33a64df551425fcc55e4d42a148795d9f25f89d4\"",
 "integrity sha512-Q8bWZ0K3J6m3N7j4mQx2zW9aX5rA1lY0Pb6vV3cH8dE2fG7hI4jK5lM6nO7pQ8rS==",
 "Traceback (most recent call last):\n  File \"app.py\", line 12, in <module>\n    main()\nKeyError: 'token'",
 "2026-11-30 10:00:00,123 WARNING token refresh failed, retrying in 5s (attempt 2/5)",
 "Error: listen EADDRINUSE: address already in use :::3000",
 "server {\n    listen 443 ssl;\n    ssl_certificate /etc/ssl/certs/site.crt;\n    ssl_certificate_key /etc/ssl/private/site.key;\n}",
 "[Unit]\nDescription=Web app\n[Service]\nExecStart=/usr/bin/node /srv/app/index.js\nRestart=always",
 "terraform {\n  required_providers {\n    aws = { source = \"hashicorp/aws\", version = \"~> 5.0\" }\n  }\n}",
 "variable \"db_password\" {\n  type      = string\n  sensitive = true\n}",
 "resource \"aws_db_instance\" \"main\" {\n  password = var.db_password\n}",
 "- name: Login to GHCR\n  uses: docker/login-action@v3\n  with:\n    registry: ghcr.io\n    username: ${{ github.actor }}\n    password: ${{ secrets.GITHUB_TOKEN }}",
 "env:\n  NODE_OPTIONS: --max-old-space-size=4096\n  CI: true",
 "The function returns an access token and a refresh token; store the refresh token securely.",
 "How do I rotate my database password without downtime on Postgres 16?",
 "Can you explain the difference between OAuth client credentials and authorization code flow?",
 "max_tokens: 2048\ntemperature: 0.2\ntop_p: 0.95",
 "model.generate(input_ids, max_new_tokens=256, pad_token_id=tokenizer.eos_token_id)",
 "tokenizer = AutoTokenizer.from_pretrained('bert-base-uncased')",
 "SECRET_KEY_LENGTH = 64\nTOKEN_TTL_SECONDS = 3600",
 "type Credentials struct {\n    Username string `json:\"username\"`\n    Password string `json:\"password\"`\n}",
 "interface LoginRequest { email: string; password: string; remember?: boolean }",
 "public class AuthService {\n    private final TokenStore tokenStore;\n}",
 "@app.post('/login')\nasync def login(form: OAuth2PasswordRequestForm = Depends()):\n    ...",
 "RUN --mount=type=secret,id=npmrc,target=/root/.npmrc npm ci",
 "ssh -i ~/.ssh/id_ed25519 -p 2222 deploy@203.0.113.10",
 "openssl req -x509 -newkey rsa:4096 -keyout key.pem -out cert.pem -days 365 -nodes",
 "-----BEGIN CERTIFICATE-----\nMIIDdzCCAl+gAwIBAgIEAgAAuTANBgkqhkiG9w0BAQUFADBaMQswCQYDVQQGEwJJ\n-----END CERTIFICATE-----",
 "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl ci@example.com",
 "| Column | Type |\n|---|---|\n| password_hash | text |\n| api_key_id | uuid |",
 "<input name=\"password\" type=\"password\" autocomplete=\"current-password\" required>",
 "redis.set(f'session:{sid}', token, ex=3600)",
 "SET_TOKEN = 'SET_TOKEN'\nCLEAR_TOKEN = 'CLEAR_TOKEN'",
 "case 'auth/invalid-token': return 'Your session expired';",
 "assert verify_password(plain, hashed) is True",
 "uuid: 3f2504e04f8911d39a0c0305e82c3301",
 "request_id=8a3f9c2e7b1d4f6a9e0c5b8d2a7f3e1c status=200 duration_ms=41",
 "PASSWORD_HASHERS = ['django.contrib.auth.hashers.Argon2PasswordHasher']",
 "Set the environment variable OPENAI_API_KEY before running the script.",
 "kubectl create secret generic db --from-literal=password=\"$DB_PASSWORD\"",
 "mysql -u root -p",
 "token_url = 'https://oauth2.googleapis.com/token'",
 "location /api/ {\n    proxy_set_header Authorization $http_authorization;\n}",
 "const secretManager = new SecretsManagerClient({ region: 'us-east-1' });",
 "The bearer of this certificate is entitled to one free coffee.",
 "{\"error\":\"invalid_grant\",\"error_description\":\"Token has been expired or revoked.\"}",
 "{\"type\":\"object\",\"properties\":{\"password\":{\"type\":\"string\",\"minLength\":8}}}",
 "Version 10.0.19045.3693 of Windows is installed.",
 "Running on http://127.0.0.1:5000 (Press CTRL+C to quit)",
 "const KEY = 'theme-preference'; localStorage.setItem(KEY, 'dark');",
 "cache_key = f\"user:{user_id}:profile\"",
 "primary_key = 'id'\nforeign_key = 'user_id'",
 "secret_santa_list = ['Ann', 'Bo']",
 "Use `git config --global credential.helper store` to cache credentials.",
]


def contexts(text):
    """The reviewer's six contexts: name -> messages."""
    return {
        "plain": [{"role": "user", "content": text}],
        "parts": [{"role": "user", "content": [{"type": "text", "text": "see:"}, {"type": "text", "text": text}]}],
        "toolargs_str": [{"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function",
                          "function": {"name": "write_file", "arguments": json.dumps({"path": "x.txt", "content": text})}}]}],
        "toolargs_obj": [{"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function",
                          "function": {"name": "write_file", "arguments": {"path": "x.txt", "content": text}}}]}],
        "tool_result": [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                                      "content": [{"type": "text", "text": text}]}]}],
        "tool_msg": [{"role": "tool", "tool_call_id": "c1", "content": json.dumps({"stdout": text, "rc": 0})}],
    }
