import sys, os
sys.path.insert(0, os.getcwd())
import privacy_filter as pf
print("base from egress_guard:", pf._BASE_PATTERNS is not pf._BUILTIN_PATTERNS)
cases = {
    # expected-hold (false negatives?)
    "fn_pw_dot": "passwor" "d=Summer2024.Pass",
    "fn_pw_paren": "password=hunter2(x)",
    "fn_pw_dollar": "password=$ecretPassw0rd",
    "fn_pw_lt": "api_key=<abcdef123456>",
    "fn_pw_brace": "token={abcdef123456}",
    "fn_quoted_tpl": 'password="${REALSECRET}"',
    "fn_ip_after_v": "ssh admin@host at v10.0.0.5",
    "fn_ip_paren_ge": "connect to host>=10.0.0.5",  # rameau-scan: allow
    "fn_ipv6_ula": "peer at fd12:3456:789a::1",
    "fn_winpath_lower": "open c:\\users\\bob\\notes.txt",
    "fn_unc": "\\\\fileserver\\share\\secret.docx",
    "fn_hex_sha256_label": "key sha256:" + "a" * 64,
    "fn_git_email": "git@corp-internal.example.com:team/repo.git",
    "fn_hostname_local": "ssh into db01.corp.internal",  # rameau-scan: allow
    "fn_tools_only": None,
    # expected-pass (false positives?)
    "fp_semver4": "upgrade to numpy 10.1.2.3",  # rameau-scan: allow
    "fp_docker_ip": "docker network 172.17.0.1 default bridge",  # rameau-scan: allow
    "fp_k8s": "kubectl get pods -o wide shows 10.244.0.5",  # rameau-scan: allow
    "fp_token_count": "token: 2048",
    "fp_token_word": "token = tokenizer.encode(text)",
    "fp_pw_prompt": "password: ********",
    "fp_email_example": "contact user@example.com",
    "fp_home_doc": "the file lives in /home/user/.bashrc",  # rameau-scan: allow user-home-path -- reviewer fixture: a synthetic home path the filter is probed with
    "fp_uuid_hex": "id 0123456789abcdef0123456789abcdef01234567ab",
    "fp_secret_key_none": "SECRET_KEY = settings.SECRET",
    "fp_auth_token_field": "auth_token: str",
    "fp_pwd_cmd": "pwd: /var/www",
    "fp_token_bool": "token=True",
    "fp_token_num": "token=123456",
}
for k, v in cases.items():
    if v is None:
        continue
    print("%-22s %s" % (k, pf.private_kinds([{"role": "user", "content": v}])))
# shapes
print("tools field only (not messages):", pf.egress_decision([{"role": "user", "content": "hi"}], "x", None))
print("name key:", pf.private_kinds([{"role": "user", "name": "alice@example.org", "content": "hi"}]))
print("bytes content:", pf.private_kinds([{"role": "user", "content": b"x"}]))
print("messages dict:", pf.private_kinds({"role": "user"}))
print("messages str:", pf.private_kinds("C:\\Users\\a\\b"))
print("deep nest 40:", pf.private_kinds([{"role": "user", "content": [[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[[["x"]]]]]]]]]]]]]]]]]]]]]]]]]]]]]]]]]]}]))
print("role value private:", pf.private_kinds([{"role": "C:\\Users\\a\\b", "content": "hi"}]))
