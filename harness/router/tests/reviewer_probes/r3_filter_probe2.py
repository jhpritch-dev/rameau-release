import sys, os
root = sys.argv[1]
sys.path.insert(0, os.path.join(root, sys.argv[2]))
import privacy_filter as pf

def j(*p):
    return "".join(p)

cases = [
    ("env OPENAI_API_KEY sk-proj", j("OPENAI_API_KEY=sk-", "proj-", "Ab3dEf6hIj9kLmN0pQ2sT4vW6yZ8aB1cD3eF5gH7")),
    ("env DB_PASSWORD", "DB_PASSWORD=Sup3rS3cretPw!"),
    ("env POSTGRES_PASSWORD", "POSTGRES_PASSWORD: Sup3rS3cretPw"),
    ("env AWS_SECRET_ACCESS_KEY", j("AWS_SECRET_ACCESS_KEY=", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")),
    ("env MY_TOKEN", "SLACK_BOT_TOKEN=a" "bcd1234efgh5678"),
    ("plain password=", "password=Sup3rS3cretPw!"),
    ("client_secret", "client_" "secret: " "9f8e7d6" "c5b4a3f2e1d0c"),
    ("yaml nested password", "db:\n  password: Sup3rS3cretPw"),
    ("hyphen x-api-key header", "x-api-k" "ey: 0a1b2c3d4e5f6a7b8c9d"),
    ("Authorization Token", "Authorization: Token 9944b09199c62bcf9418ad846dd0e4bbdfc6ee4b"),  # rameau-scan: allow
]
for name, text in cases:
    print(f"{name:35s} -> {pf.private_kinds([{'role': 'user', 'content': text}])}")
