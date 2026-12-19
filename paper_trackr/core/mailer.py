import smtplib
import ssl
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from paper_trackr.config.global_settings import TEMPLATE_FILE, NEWSLETTER_OUTPUT, write_private
from paper_trackr.core.renderer import compose_email_body
from paper_trackr.core.email_renderer import render_email


# send newsletter email with new papers
class UncertainDelivery(SystemExit):
    """The server may have accepted the message before the connection failed."""


# send newsletter email with new papers
def send_email(articles, sender_email, receiver_email, password):
    if not articles:
        return

    msg = MIMEMultipart("alternative")
    subject, plain, html_body = render_email(articles)
    msg["Subject"] = subject
    msg["From"] = sender_email
    msg["To"] = receiver_email
    msg["X-Entity-Ref-ID"] = "null" # avoid grouping/threading emails by gmail (each email should apper as a new email, even if it has the same subject)

    msg.attach(MIMEText(plain, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))
     
    submitting = accepted = False
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(),
                              timeout=30) as server:
            server.login(sender_email, password)
            submitting = True
            server.sendmail(sender_email, receiver_email, msg.as_string())
            accepted = True
    except OSError as exc:
        if accepted:
            return
        if submitting and not isinstance(exc, (smtplib.SMTPResponseException, smtplib.SMTPRecipientsRefused)):
            raise UncertainDelivery("SMTP acceptance unknown. Verify before retrying.") from None
        raise SystemExit("Email delivery failed. Check SMTP access and account settings.") from None


# save newsletter html using template
def save_newsletter_html(articles):
    html_body = compose_email_body(TEMPLATE_FILE, articles)
    write_private(NEWSLETTER_OUTPUT, html_body)
    print("Newsletter HTML saved.")
