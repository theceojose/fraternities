import base64
import io

from PIL import Image

from odoo.tests import HttpCase, tagged

from .common import FraternityCommon


@tagged("post_install", "-at_install")
class TestPublic(HttpCase, FraternityCommon):
    """What somebody without a session gets."""

    def test_the_logo_of_a_body_is_not_public(self):
        """With numbers in a row anybody saw how many bodies there are, and what."""

        def logo(colour):
            output = io.BytesIO()
            Image.new("RGB", (40, 40), colour).save(output, "PNG")
            return base64.b64encode(output.getvalue())

        companies = {body: body.company_id for body in (self.lodge_a, self.lodge_b)}
        companies[self.lodge_a].logo, companies[self.lodge_b].logo = logo("red"), logo("blue")
        self.user_secretary_a.password = "secretary of a"
        self.env.flush_all()

        def read(url):
            return self.url_open(url).content

        def drawn(company):
            return base64.b64decode(company.logo_web)

        for login, password in ((None, None), (self.user_secretary_a.login, "secretary of a")):
            self.authenticate(login, password)
            for url in ("/web/binary/company_logo?company=%s", "/logo?company=%s", "/web/image/res.company/%s/logo", "/web/image/res.company/%s/logo_web"):
                self.assertNotIn(read(url % companies[self.lodge_b].id), (drawn(companies[self.lodge_b]), base64.b64decode(companies[self.lodge_b].logo)), url)
        self.assertEqual(read(f"/web/binary/company_logo?company={companies[self.lodge_a].id}"), drawn(companies[self.lodge_a]))
