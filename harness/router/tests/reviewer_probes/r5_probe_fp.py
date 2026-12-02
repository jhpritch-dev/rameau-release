import sys
sys.path.insert(0, sys.argv[1])
import privacy_filter as pf
H64 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
T = [
 "const token = await getToken();",
 "let token = await fetchToken(url)",
 "const password = await bcrypt.hash(pw, 10)",
 "token: process.env.TOKEN",
 "password: !Ref DbPassword",
 "token = 'Bearer ' + t",
 "\"password\": \"{{ .Values.pw }}\"",
 "api_key=st.secrets['x']",
 "password: ${{ secrets.DB_PASSWORD }}",
 "      GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}",
 "apiKey: import.meta.env.VITE_API_KEY",
 "token := r.Header.Get(\"X\")",
 "PASSWORD=$(openssl rand -hex 16)",
 "token = None",
 "password = input('pw: ')",
 "token = new_token",
 "token = response.token",
 "password = hash_password(raw)",
 "return {'token': token}",
 "accessToken = data.accessToken",
 "const { token } = useAuth();",
 "token = tokenizer.encode(text)",
 "token = next(tokens)",
 "secret = secrets.token_hex(32)",
 "password=pass",
 "Token: abc is not valid -- why?",
 f"{H64}  ubuntu.iso",
 f"Digest: {H64}",
 "docker image id " + H64[:64],
 "uuid 550e8400e29b41d4a716446655440000 found",
 "pip install torch==2.1.0+cu118",
 "ping 8.8.8.8",
 "mount //nas/share",
 "Contact support@github.com",
 "author: Jane <jane@gmail.com>",
 "hostname mypi.local resolves via mDNS",  # rameau-scan: allow
 "see https://wiki.corp/page",  # rameau-scan: allow
 "kubectl config set-credentials admin --token=$TOKEN",
 "curl -u" " admin:admin http://x",
 "aws configure set aws_secret_access_key $KEY",
]
n = 0
for t in T:
    k = pf.private_kinds([{"role": "user", "content": t}])
    c = pf.credential_kinds([{"role": "user", "content": t}])
    n += bool(k)
    print(f"{'HOLD' if k else 'pass'} leak={'Y' if c else '-'} {','.join(k) or '-':18s} {t!r}")
print(n, len(T))
