"""Email the PDF and EPUB. All settings come from environment variables (GitHub secrets)."""

import os
import re
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path


def email_is_configured() -> bool:
    return bool(os.getenv("EMAIL_TO"))


def attach(message: EmailMessage, path: Path) -> None:
    subtype = {".pdf": "pdf", ".epub": "epub+zip"}[path.suffix]
    message.add_attachment(path.read_bytes(), maintype="application", subtype=subtype, filename=path.name)


def send_report(files: list, entries: list, checked: int) -> None:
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
    lines = [f"{count} matching of {checked} new papers. The full digest is attached: "
             "the PDF for a computer, the EPUB for Apple Books or Kindle.", ""]
    for number, entry in enumerate(entries, start=1):
        paper = entry["paper"]
        lines += [f"{number}. {paper.title}", f"   {paper.abstract_url}", ""]
    lines.append("Sent automatically by your arXiv digest on GitHub Actions.")

    message = EmailMessage()
    message["Subject"] = f"arXiv digest {datetime.now():%Y-%m-%d}: {count} paper{'s' if count != 1 else ''}"
    message["From"] = user
    message["To"] = ", ".join(recipients)
    message.set_content("\n".join(lines))
    for path in files:
        attach(message, Path(path))

    # Optional: also deliver the EPUB straight to a Kindle.
    kindle = None
    epubs = [Path(path) for path in files if Path(path).suffix == ".epub"]
    if os.getenv("KINDLE_EMAIL") and epubs:
        kindle = EmailMessage()
        kindle["Subject"] = epubs[0].stem
        kindle["From"] = user
        kindle["To"] = os.environ["KINDLE_EMAIL"].strip()
        kindle.set_content("arXiv digest attached.")
        attach(kindle, epubs[0])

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
        if kindle:
            try:
                server.send_message(kindle)
                print("EPUB sent to Kindle.")
            except smtplib.SMTPException as error:
                # The main email is already out, so do not fail the run.
                print(f"Could not send to Kindle: {error!r}")
    print(f"Email sent to {len(recipients)} recipient(s).")
