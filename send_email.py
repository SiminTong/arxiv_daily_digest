"""Email the PDF. All settings come from environment variables (GitHub secrets)."""

import os
import re
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path


def email_is_configured() -> bool:
    return bool(os.getenv("EMAIL_TO"))


def send_report(pdf_path: Path, entries: list, checked: int) -> None:
    missing = [name for name in ("SMTP_USER", "SMTP_PASSWORD") if not os.getenv(name)]
    if missing:
        raise RuntimeError(f"EMAIL_TO is set, but these secrets are missing: {', '.join(missing)}")

    host = os.getenv("SMTP_HOST") or "smtp.gmail.com"
    port = int(os.getenv("SMTP_PORT") or 465)
    user = os.environ["SMTP_USER"].strip()
    password = os.environ["SMTP_PASSWORD"].strip()
    if host == "smtp.gmail.com":
        password = re.sub(r"\s", "", password)  # Google shows app passwords with spaces
    recipients = [r.strip() for r in re.split(r"[,;]", os.environ["EMAIL_TO"]) if r.strip()]

    count = len(entries)
    lines = [f"{count} matching of {checked} new papers. The full digest is attached.", ""]
    for number, entry in enumerate(entries, start=1):
        paper = entry["paper"]
        lines += [f"{number}. {paper.title}", f"   {paper.abstract_url}", ""]
    lines.append("Sent automatically by your arXiv digest on GitHub Actions.")

    message = EmailMessage()
    message["Subject"] = f"arXiv digest {datetime.now():%Y-%m-%d}: {count} paper{'s' if count != 1 else ''}"
    message["From"] = user
    message["To"] = ", ".join(recipients)
    message.set_content("\n".join(lines))
    message.add_attachment(Path(pdf_path).read_bytes(), maintype="application", subtype="pdf",
                           filename=Path(pdf_path).name)

    context = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(host, port, timeout=60, context=context)
    else:
        server = smtplib.SMTP(host, port, timeout=60)
    with server:
        if port != 465:
            server.starttls(context=context)
        server.login(user, password)
        server.send_message(message)
    print(f"Email sent to {len(recipients)} recipient(s).")
