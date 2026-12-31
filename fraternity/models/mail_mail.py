import re

from odoo import _, api, models, tools
from odoo.tools import html2plaintext

# Records whose emails say nothing: the content is read inside the system.
RESERVED_MODEL_PREFIXES = ("fraternity.",)
# Their names do not leave in any email.
RESERVED_CATALOGUES = (
    "fraternity.order",
    "fraternity.body.type",
    "fraternity.track",
    "fraternity.degree",
    "fraternity.office",
)


class MailMail(models.Model):
    _inherit = "mail.mail"

    def _fraternity_is_reserved(self):
        self.ensure_one()
        return bool(self.model) and self.model.startswith(RESERVED_MODEL_PREFIXES)

    def _prepare_outgoing_list(self, mail_server=False, doc_to_followers=None):
        """Replace the content of reserved emails with a neutral notice."""
        emails = super()._prepare_outgoing_list(mail_server=mail_server, doc_to_followers=doc_to_followers)
        reserved = self._fraternity_is_reserved()
        for email in emails:
            partner = email.get("partner_id")
            if reserved:
                lang = partner.lang if partner else self.env.lang
                notice = self.with_context(lang=lang)._fraternity_neutral_notice()
                email.update(notice, attachments=[])
                email["body_alternative"] = html2plaintext(email["body"])
            elif partner and partner.sudo().fraternity_member_ids:
                # A file of the body would undo what the text does not say.
                email["attachments"] = []
        return emails

    @api.model
    def _fraternity_neutral_notice(self):
        """Subject and body that say neither the body, the order nor the matter."""
        url = f"{self.get_base_url()}/web"
        return {
            "subject": _("You have a new notice"),
            "body": str(
                self.env["ir.qweb"]._render(
                    "fraternity.neutral_notice", {"url": url, "text": _("You have a new notice. Sign in to read it.")}
                )
            ),
        }


class IrMailServer(models.Model):
    _inherit = "ir.mail_server"

    @api.model
    @tools.ormcache()
    def _fraternity_reserved_words(self):
        """Names that no email may carry: bodies, companies, orders, degrees."""
        env = self.env(su=True, context={"active_test": False})
        words = set()
        languages = [code for code, _name in env["res.lang"].get_installed()] or ["en_US"]
        for body in env["fraternity.body"].search([]):
            words |= {body.name, body.display_name, body.company_id.name}
        for lang in languages:
            # The sender of a message is the user of an office, and some
            # offices ("Worshipful Master") are enough to know what this is.
            for model in RESERVED_CATALOGUES:
                words |= set(env[model].with_context(lang=lang, active_test=False).search([]).mapped("name"))
        words = sorted((word.strip() for word in words if word and len(word.strip()) > 2), key=len, reverse=True)
        return tuple(words)

    @api.model
    @tools.ormcache()
    def _fraternity_reserved_contacts(self):
        """Email, web and phone of each body: the footer of Odoo prints them."""
        companies = self.env(su=True, context={"active_test": False})["fraternity.body"].search([]).company_id
        host = re.sub(r"^https?://|/.*$", "", self.get_base_url())
        contacts = set()
        for company in companies:
            website = re.sub(r"^https?://|/+$", "", company.website or "")
            # The links to this same system must go on working.
            if website and website.split("/")[0] != host:
                contacts |= {f"https://{website}", f"http://{website}", website}
            contacts |= {company.email, company.phone}
        return tuple(sorted((text for text in contacts if text), key=len, reverse=True))

    @api.model
    def _fraternity_remove_contacts(self, text):
        for contact in self._fraternity_reserved_contacts():
            text = re.sub(rf"(?<!\w){re.escape(contact)}(?!\w)", "", text or "", flags=re.IGNORECASE)
        return text

    @api.model
    def _fraternity_neutralise(self, text):
        """Replace the reserved names in a text or HTML string."""
        if not text:
            return text
        words = self._fraternity_reserved_words()
        neutral = self.env["ir.config_parameter"].sudo().get_param("fraternity.neutral_name") or _("Administration")
        text = str(text)
        for start in range(0, len(words), 200):
            chunk = words[start : start + 200]
            variants = {word for word in chunk} | {tools.html_escape(word) for word in chunk}
            pattern = "|".join(re.escape(str(word)) for word in sorted(variants, key=len, reverse=True))
            text = re.sub(rf"(?<!\w)(?:{pattern})(?!\w)", neutral, text, flags=re.IGNORECASE)
        # The logo of the company, and the technical names in the headers.
        text = re.sub(r"<img[^>]*src=[\"'][^\"']*logo[^\"']*[\"'][^>]*>", "", text)
        return text

    @api.model
    def _build_email__(self, email_from, email_to, subject, body, **kwargs):  # noqa: PLW3201
        """Last door before the network, whoever wrote the message."""
        clean = self._fraternity_neutralise
        for name in ("body_alternative", "reply_to"):
            if kwargs.get(name):
                kwargs[name] = clean(kwargs[name])
        if kwargs.get("body_alternative"):
            kwargs["body_alternative"] = self._fraternity_remove_contacts(kwargs["body_alternative"])
        for name in ("message_id", "references"):
            if kwargs.get(name):
                kwargs[name] = re.sub(r"fraternity[\w.]*", "record", kwargs[name])
        if kwargs.get("object_id"):
            kwargs["object_id"] = re.sub(r"fraternity[\w.]*", "record", kwargs["object_id"])
        kwargs["headers"] = {
            key: value
            for key, value in (kwargs.get("headers") or {}).items()
            if key not in ("X-Odoo-Objects", "X-Odoo-Message-Id")
        }
        body = self._fraternity_remove_contacts(clean(body))
        return super()._build_email__(clean(email_from), email_to, clean(subject), body, **kwargs)
