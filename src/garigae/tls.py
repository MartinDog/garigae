"""관리 서버의 HTTPS. 사내에서만 쓸 인증서를 만들고, 이 PC가 믿도록 등록한다.

인증 기관(CA)을 만들지 않고 서버 인증서 하나를 직접 믿게 한다. 그래서 개인키가 새어 나가도
이 서버인 척할 수 있을 뿐, 다른 사이트의 인증서를 만들어 내지는 못한다.
키와 인증서는 cryptography나 openssl로 만든다. 직접 구현하지 않는다.
"""

import argparse
import hashlib
import ipaddress
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Tuple

from . import config

CERT, KEY = "tls.crt", "tls.key"
# macOS는 825일보다 긴 서버 인증서를 믿지 않는다.
DAYS = 820


def names(host: Optional[str] = None) -> Tuple[List[str], List[str]]:
    """인증서에 넣을 이 PC의 이름과 IP 주소."""
    from . import server

    dns, ips = ["localhost"], ["127.0.0.1"]
    name = socket.gethostname().split(".")[0].lower()
    if name and name.replace("-", "").isalnum() and name.isascii():
        dns += [name, name + ".local"]
    for value in [server._lan_address()] + ([host] if host else []):
        try:
            value = str(ipaddress.ip_address(value))
            kind = ips
        except ValueError:
            if not value.isascii() or not value.replace("-", "").replace(".", "").isalnum():
                if value == host:
                    raise ValueError(f"주소가 올바르지 않습니다: {value}") from None
                continue
            kind = dns
        if value not in kind:
            kind.append(value)
    return list(dict.fromkeys(dns)), ips


def _with_cryptography(dns: List[str], ips: List[str]) -> Tuple[bytes, bytes]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "garigae server")])
    now = datetime.now(timezone.utc)
    usage = dict.fromkeys(("content_commitment", "key_encipherment", "data_encipherment", "key_agreement",
                           "key_cert_sign", "crl_sign", "encipher_only", "decipher_only"), False)
    cert = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=DAYS))
        .add_extension(x509.SubjectAlternativeName(
            [x509.DNSName(d) for d in dns] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]), False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .add_extension(x509.KeyUsage(digital_signature=True, **usage), True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), True)
        .sign(key, hashes.SHA256())
    )
    return (
        cert.public_bytes(serialization.Encoding.PEM),
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption()),
    )


def _with_openssl(program: str, dns: List[str], ips: List[str]) -> Tuple[bytes, bytes]:
    san = ",".join(["DNS:" + d for d in dns] + ["IP:" + i for i in ips])
    with tempfile.TemporaryDirectory() as temp:
        conf, cert, key = (Path(temp) / n for n in ("conf", CERT, KEY))
        conf.write_text(
            "[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=ext\n[dn]\nCN=garigae server\n[ext]\n"
            f"subjectAltName={san}\nbasicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature\nextendedKeyUsage=critical,serverAuth\n", "ascii")
        commands = (
            [program, "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(key)],
            [program, "req", "-new", "-x509", "-sha256", "-days", str(DAYS), "-config", str(conf),
             "-key", str(key), "-out", str(cert)],
        )
        for command in commands:
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
        return cert.read_bytes(), key.read_bytes()


def make(directory: Path, host: Optional[str] = None) -> dict:
    """새 인증서와 개인키를 저장한다. 설정에 적어 둘 이름과 끝나는 날을 돌려준다."""
    dns, ips = names(host)
    try:
        cert, key = _with_cryptography(dns, ips)
    except ImportError:
        program = shutil.which("openssl")
        if not program:
            raise ValueError(
                f'인증서를 만들 도구가 없습니다. 먼저 실행하세요: "{sys.executable}" -m pip install cryptography'
            ) from None
        try:
            cert, key = _with_openssl(program, dns, ips)
        except (OSError, subprocess.SubprocessError) as e:
            raise ValueError(f"openssl로 인증서를 만들지 못했습니다. ({e})") from e
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in ((KEY, key), (CERT, cert)):
        part = directory / (name + ".part")
        if part.exists():
            part.unlink()
        fd = os.open(str(part), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(part, directory / name)
    until = datetime.now() + timedelta(days=DAYS - 1)
    return {"names": dns + ips, "until": until.strftime("%Y-%m-%d")}


def prints(path: Path) -> dict:
    """인증서의 지문. 직원 PC의 화면에 나온 지문과 비교할 때 쓴다."""
    der = ssl.PEM_cert_to_DER_cert(path.read_text("ascii"))
    colons = lambda digest: ":".join(digest[i:i + 2] for i in range(0, len(digest), 2)).upper()  # noqa: E731
    return {
        "sha1": colons(hashlib.sha1(der).hexdigest()),  # 윈도우의 확인 창은 SHA-1 지문을 보여 준다.
        "sha256": colons(hashlib.sha256(der).hexdigest()),
    }


def trust(path: Path, platform: str = sys.platform, run=subprocess.run) -> bool:
    """이 PC의 현재 사용자가 인증서를 믿게 한다. 운영체제가 확인 창을 띄운다."""
    if platform == "win32":
        command = ["certutil", "-user", "-addstore", "Root", str(path)]
    elif platform == "darwin":
        keychain = Path.home() / "Library" / "Keychains" / "login.keychain-db"
        command = ["security", "add-trusted-cert", "-r", "trustRoot", "-p", "ssl", "-k", str(keychain), str(path)]
    else:
        return False
    try:
        return run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _show(directory: Path, saved: dict) -> None:
    about = dict(saved, **prints(directory / CERT))
    print(f"  주소         {', '.join(about['names'])}")
    print(f"  끝나는 날    {about['until']}")
    print(f"  지문 SHA-1   {about['sha1']}")
    print(f"  지문 SHA-256 {about['sha256']}")


def main(argv: List[str], system=None) -> int:
    from . import autostart, server

    p = argparse.ArgumentParser(
        prog="garigae https",
        description="관리 서버와 주고받는 내용을 암호화합니다. 켜면 직원 PC마다 인증서를 한 번 등록해야 합니다.",
    )
    p.add_argument("action", choices=["on", "off", "status"],
                   help="on: 인증서를 만들고 켬(이미 있으면 새로 만듦), off: 끔, status: 상태 보기")
    p.add_argument("--host", help="직원 PC가 이 서버를 부르는 이름이나 IP 주소를 인증서에 더함")
    p.add_argument("--data", type=Path, default=None, metavar="DIR", help="관리 서버의 저장 폴더")
    args = p.parse_args(argv)
    directory = (args.data or config.path().parent).resolve()
    settings = server.load_settings(directory)

    if args.action == "status":
        on = isinstance(settings.get("https"), dict) and (directory / CERT).exists()
        print("HTTPS: " + ("켜짐" if on else "꺼짐"))
        if on:
            _show(directory, settings["https"])
        return 0

    if args.action == "on":
        made = make(directory, args.host)
        print("인증서를 만들었습니다.")
        _show(directory, made)
        if sys.platform in ("win32", "darwin"):
            print("이 PC에 인증서를 등록합니다. 확인 창이 뜨면 지문을 비교하고 '예'를 누르세요.")
            if not trust(directory / CERT):
                print(f"등록하지 못했습니다. {directory / CERT} 파일을 직접 등록하세요.", file=sys.stderr)

    # 실행 중인 서버는 설정을 기억하고 있다. 끈 다음에 고치고 다시 켠다.
    try:
        port = json.loads(server._lock_path(directory).read_text("utf-8"))["port"]
    except (OSError, ValueError, KeyError, TypeError):
        port = 8787
    running = server.control(directory, "stop") is not None
    until = time.time() + 10
    while running and time.time() < until and server.control(directory):
        time.sleep(0.2)
    settings = server.load_settings(directory)
    if args.action == "on":
        settings["https"] = made
    else:
        settings.pop("https", None)
    server.save_settings(directory, settings)
    print("HTTPS를 " + ("켰습니다." if args.action == "on" else "껐습니다."))

    system = system or autostart.backend()
    if running and system is not None and system.registered():
        system.start(autostart.command(directory, port))
        if autostart._wait(directory, autostart.WAIT_SECONDS):
            print("관리 서버를 다시 실행했습니다.")
            running = False
    if running:
        print("관리 서버를 껐습니다. garigae serve로 다시 실행하세요.")
    print("직원 PC에서는 현황판의 '직원 PC에 확장 설치' 주소를 다시 열어 처음부터 진행하세요." if args.action == "on"
          else "직원 PC에서는 확장을 다시 내려받아 넣으세요. 등록했던 garigae server 인증서는 지워도 됩니다.")
    return 0
