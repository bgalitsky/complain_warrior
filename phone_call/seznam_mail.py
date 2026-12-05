"""Seznam SMTP and IMAP for one authenticated Complaint Warrior case thread."""
import hashlib
import imaplib
import mimetypes
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from email import policy
from email.headerregistry import Address
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate, getaddresses, make_msgid
from html.parser import HTMLParser
from pathlib import Path


def new_thread_id():
    return "SZ-" + secrets.token_hex(16)


def managed_case_db():
    # Legacy stand-alone Gmail tools enumerate their entire complaint database.
    base = Path(os.environ.get("CW_DB_PATH", "cw_store.sqlite"))
    path = Path(os.environ.get("CW_SEZNAM_CASE_DB", base.parent / "seznam" / base.name))
    if path.resolve() == base.resolve():
        raise ValueError("CW_SEZNAM_CASE_DB must be separate from the Gmail case database.")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def mailbox_settings():
    mailbox = os.environ.get("CW_SEZNAM_MAILBOX", "").strip().lower()
    password = os.environ.get("CW_SEZNAM_PASSWORD", "")
    if not mailbox or not password:
        raise RuntimeError("The operator must configure CW_SEZNAM_MAILBOX and CW_SEZNAM_PASSWORD for case mail.")
    address = Address(addr_spec=mailbox)
    domain = os.environ.get("CW_SEZNAM_REPLY_DOMAIN", address.domain).strip().lower()
    if not address.domain or not re.fullmatch(r"[a-z0-9.-]+\.[a-z0-9-]+", domain):
        raise ValueError("Configure a valid Seznam mailbox and reply domain.")
    return mailbox, password, domain


class _PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"head", "style", "script"}:
            self.hidden += 1
        if tag in {"br", "p", "div", "li", "tr"}:
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag in {"head", "style", "script"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


@dataclass
class CaseMessage:
    key: str
    direction: str
    status: str
    email: EmailMessage

    @property
    def text(self):
        part = self.email.get_body(preferencelist=("plain", "html"))
        if part is None:
            return ""
        data = part.get_payload(decode=True) or b""
        try:
            body = data.decode(part.get_content_charset() or "utf-8", errors="replace")
        except LookupError:
            body = data.decode("utf-8", errors="replace")
        if part.get_content_type() == "text/html":
            parser = _PlainHTML()
            parser.feed(body)
            return "".join(parser.text).strip()
        return body.strip()


def _message(row):
    return CaseMessage(row["mail_key"], row["direction"], row["status"],
                       BytesParser(policy=policy.default).parsebytes(row["raw"]))


_ROUTE = re.compile(r"case-[a-f0-9]{32}")
_ROUTE_HEADERS = ("To", "Cc", "Delivered-To", "X-Original-To", "Envelope-To", "X-Envelope-To")


class CaseMailbox:
    """All SQL, IMAP routing and delivery receipts are scoped to this case and owner."""
    where = "owner=? AND complaint_id=? AND thread_id=?"

    def __init__(self, path, owner, complaint_id, thread_id):
        if not re.fullmatch(r"SZ-[a-f0-9]{32}", thread_id):
            raise ValueError("Invalid managed mail thread.")
        self.path = path
        self.scope = (owner, complaint_id, thread_id)
        self.route = "case-" + thread_id[3:]
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS cw_seznam_messages (
                seq INTEGER PRIMARY KEY, owner TEXT NOT NULL, complaint_id TEXT NOT NULL,
                thread_id TEXT NOT NULL, mail_key TEXT NOT NULL, direction TEXT NOT NULL,
                status TEXT NOT NULL, message_id TEXT NOT NULL, reply_address TEXT, raw BLOB NOT NULL,
                claim_until REAL NOT NULL DEFAULT 0, recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (owner, complaint_id, thread_id, mail_key),
                UNIQUE (owner, complaint_id, thread_id, direction, message_id),
                FOREIGN KEY (owner, complaint_id) REFERENCES complaints(user_email, complaint_id)
                    ON DELETE CASCADE)""")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def history(self):
        with self.db() as db:
            rows = db.execute(f"SELECT * FROM cw_seznam_messages WHERE {self.where} ORDER BY seq",
                              self.scope).fetchall()
        return [_message(row) for row in rows]

    def reply_since_last_send(self):
        with self.db() as db:
            row = db.execute(f"""SELECT direction, recorded_at FROM cw_seznam_messages WHERE {self.where}
                AND status IN ('sent', 'received') ORDER BY seq DESC LIMIT 1""", self.scope).fetchone()
        if row and row["direction"] == "in":
            return row["recorded_at"] + "Z"
        return None

    def _receipt(self, key):
        with self.db() as db:
            row = db.execute(f"SELECT message_id, status FROM cw_seznam_messages WHERE {self.where} AND mail_key=?",
                             (*self.scope, key)).fetchone()
        if row is None:
            return None
        if row["status"] != "sent":
            raise RuntimeError("Delivery is unconfirmed or still in progress. Check the case before sending another copy.")
        return {"id": row["message_id"], "threadId": self.scope[2]}

    def send(self, draft_key, name, recipient, subject, body, attachments):
        key = "draft:" + draft_key
        receipt = self._receipt(key)
        if receipt:
            return receipt
        mailbox, password, domain = mailbox_settings()
        with self.db() as db:
            history = db.execute(f"""SELECT message_id, status, reply_address FROM cw_seznam_messages
                                     WHERE {self.where} ORDER BY seq""", self.scope).fetchall()
        alias = next((m["reply_address"] for m in history if m["reply_address"]), self.route + "@" + domain)
        msg = EmailMessage(policy=policy.SMTP)
        display = " ".join((name or "").split())[:120]
        msg["From"] = Address(display_name=(display + " via Complaint Warrior").strip() if display else "Complaint Warrior",
                              addr_spec=mailbox)
        msg["To"] = Address(addr_spec=recipient)
        msg["Reply-To"] = alias
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=True)
        mid = make_msgid(idstring=self.route, domain=mailbox.split("@", 1)[1])
        msg["Message-ID"] = mid
        parents = [m["message_id"] for m in history if m["status"] in {"sent", "received"}
                   and re.fullmatch(r"<[^<>\s]+>", m["message_id"])]
        if parents:
            msg["In-Reply-To"] = parents[-1]
            msg["References"] = " ".join(parents[-20:])
        msg.set_content(body)
        for attachment in attachments:
            path = Path(attachment)
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            major, minor = mime.split("/", 1)
            msg.add_attachment(path.read_bytes(), maintype=major, subtype=minor, filename=path.name)

        # Authenticate before reserving a send. An uncertain DATA acknowledgement
        # must never cause a silent repeat on the next automated step.
        with closing(smtplib.SMTP_SSL("smtp.seznam.cz", 465, timeout=20,
                                      context=ssl.create_default_context())) as smtp:
            smtp.login(mailbox, password)
            with self.db() as db:
                inserted = db.execute("""INSERT INTO cw_seznam_messages
                    (owner,complaint_id,thread_id,mail_key,direction,status,message_id,reply_address,raw)
                    VALUES (?,?,?,?,'out','sending',?,?,?)
                    ON CONFLICT(owner,complaint_id,thread_id,mail_key) DO NOTHING""",
                    (*self.scope, key, mid, alias, msg.as_bytes())).rowcount
            if not inserted:
                receipt = self._receipt(key)
                if receipt is None:
                    raise RuntimeError("The other send attempt was rejected. You can try again.")
                return receipt
            try:
                smtp.send_message(msg, from_addr=mailbox, to_addrs=[recipient])
            except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError,
                    smtplib.SMTPNotSupportedError):
                with self.db() as db:
                    db.execute(f"DELETE FROM cw_seznam_messages WHERE {self.where} AND mail_key=?", (*self.scope, key))
                raise
            except OSError as exc:
                with self.db() as db:
                    db.execute(f"UPDATE cw_seznam_messages SET status='unconfirmed' WHERE {self.where} AND mail_key=?",
                               (*self.scope, key))
                raise RuntimeError("Seznam did not confirm delivery. Check the case before sending another copy.") from exc
            with self.db() as db:
                db.execute(f"UPDATE cw_seznam_messages SET status='sent' WHERE {self.where} AND mail_key=?",
                           (*self.scope, key))
        return {"id": mid, "threadId": self.scope[2]}

    def _matches(self, msg, aliases, outgoing_ids, mailbox):
        addresses = getaddresses([str(h) for name in _ROUTE_HEADERS for h in msg.get_all(name, [])])
        routed = {addr.lower() for _, addr in addresses if _ROUTE.fullmatch(addr.lower().split("@")[0])}
        if mailbox in {x.lower() for _, x in getaddresses([str(msg.get("From", ""))])}:
            return False
        refs = set(re.findall(r"<[^<>\s]+>", " ".join(str(h) for name in ("References", "In-Reply-To")
                                                       for h in msg.get_all(name, []))))
        if any(route != self.route for ref in refs for route in _ROUTE.findall(ref)):
            return False
        if routed:
            return bool(routed & aliases) and routed <= aliases
        return bool(refs & outgoing_ids)

    def sync(self):
        with self.db() as db:
            outbound = db.execute(f"SELECT reply_address,message_id FROM cw_seznam_messages WHERE {self.where} AND direction='out'",
                                  self.scope).fetchall()
            seen = {r[0] for r in db.execute(f"SELECT mail_key FROM cw_seznam_messages WHERE {self.where} AND direction='in'",
                                             self.scope)}
        if not outbound:
            return
        mailbox, password, _ = mailbox_settings()
        parser = BytesParser(policy=policy.default)
        aliases = {row["reply_address"] for row in outbound}
        outgoing_ids = {row["message_id"] for row in outbound}
        headers = (*_ROUTE_HEADERS, "References", "In-Reply-To")
        criteria = ["OR"] * (len(headers) - 1)
        for header in headers:
            criteria.extend(["HEADER", header, self.route])
        with imaplib.IMAP4_SSL("imap.seznam.cz", 993, ssl_context=ssl.create_default_context(), timeout=20) as imap:
            imap.login(mailbox, password)
            if imap.select("INBOX", readonly=True)[0] != "OK":
                raise RuntimeError("Could not open the Seznam inbox.")
            validity = imap.response("UIDVALIDITY")[1][0]
            status, data = imap.uid("SEARCH", None, *criteria)
            if status != "OK":
                raise RuntimeError("Could not check the Seznam inbox.")
            for uid in (data[0] or b"").split():
                key = "imap:%s:%s" % ((validity or b"").decode(), uid.decode())
                if validity and key in seen:
                    continue
                status, parts = imap.uid("FETCH", uid, "(BODY.PEEK[])")
                if status != "OK":
                    raise RuntimeError("Could not read a Seznam reply.")
                raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
                if raw is None:
                    continue
                msg = parser.parsebytes(raw, headersonly=True)
                if not self._matches(msg, aliases, outgoing_ids, mailbox):
                    continue
                mid = str(msg.get("Message-ID") or hashlib.sha256(raw).hexdigest())
                with self.db() as db:
                    db.execute("""INSERT OR IGNORE INTO cw_seznam_messages
                        (owner,complaint_id,thread_id,mail_key,direction,status,message_id,raw)
                        VALUES (?,?,?,?,'in','received',?,?)""",
                        (*self.scope, key if validity else "id:"+mid, mid, raw))

    @contextmanager
    def next_reply(self):
        """Lease the oldest unhandled reply so parallel workflow runs cannot send twice."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(f"""SELECT * FROM cw_seznam_messages WHERE {self.where}
                AND direction='in' AND claim_until>=0 ORDER BY seq LIMIT 1""", self.scope).fetchone()
            if row is not None and row["claim_until"] <= time.time():
                lease = time.time() + 600
                db.execute("UPDATE cw_seznam_messages SET claim_until=? WHERE seq=?", (lease, row["seq"]))
            else:
                row = None
        if row is None:
            yield None
            return
        completed = False
        try:
            yield _message(row)
            completed = True
        finally:
            with self.db() as db:
                db.execute("UPDATE cw_seznam_messages SET claim_until=? WHERE seq=? AND claim_until=?",
                           (-1 if completed else 0, row["seq"], lease))
