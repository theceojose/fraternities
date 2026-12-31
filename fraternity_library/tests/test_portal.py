from odoo.tests import HttpCase, tagged

from .common import LibraryCommon

URL = "/my/fraternity/documents"


@tagged("post_install", "-at_install")
class TestLibraryPortal(HttpCase, LibraryCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.portal_novice = cls._create_portal_user(cls.novice_a)
        cls.portal_both = cls._create_portal_user(cls.purser_a)
        cls.circular = cls._create_document(cls.grand, "Letter for all", audience="below", needs_ack=True)
        cls.reserved = cls._create_document(cls.grand, "Letter of keepers", audience="below", degree_id=cls.degree_3.id)
        cls.of_lodge_b = cls._create_document(cls.lodge_b, "Letter of the other lodge")
        cls.draft = cls._create_document(cls.lodge_a, "Unfinished letter")
        (cls.circular | cls.reserved | cls.of_lodge_b).action_publish()

    def _login(self, user):
        self.authenticate(user.login, user.login)

    def _file_url(self, document):
        return f"{URL}/{document.id}/file/{document.attachment_ids.id}"

    def test_list_read_and_acknowledge(self):
        self._login(self.portal_both)
        page = self.url_open(URL).text
        for name, shown in (("Letter for all", True), ("Letter of keepers", True), ("Letter of the other lodge", True), ("Unfinished letter", False)):
            self.assertEqual(name in page, shown, name)
        home = self.url_open("/my").text
        self.assertIn("fraternity_document_count", home)
        counters = self.make_jsonrpc_request("/my/counters", {"counters": ["fraternity_document_count"]})
        self.assertEqual(counters["fraternity_document_count"], 3)

        page = self.url_open(f"{URL}/{self.circular.id}").text
        self.assertIn(f"{URL}/{self.circular.id}/acknowledge", page)
        receipts = self._receipt(self.circular, self.purser_a)
        self.assertEqual(receipts.mapped("state"), ["read", "read"])
        response = self.url_open(self._file_url(self.circular))
        self.assertEqual(response.content, b"Content of Letter for all")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertNotIn("public", response.headers.get("Cache-Control", ""))

        # Read ones go last.
        page = self.url_open(URL).text
        self.assertGreater(page.index("Letter for all"), page.index("Letter of keepers"))

        response = self.url_open(f"{URL}/{self.circular.id}/acknowledge", data={"csrf_token": self.csrf_token()})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(f"{URL}/{self.circular.id}/acknowledge", response.text)
        self.env.invalidate_all()
        self.assertEqual(receipts.mapped("state"), ["acknowledged"] * 2)
        self.assertEqual(self.url_open(f"{URL}/{self.reserved.id}/acknowledge", data={"csrf_token": self.csrf_token()}).status_code, 404)

    def test_filters(self):
        self._login(self.portal_both)
        page = self.url_open(f"{URL}?body={self.lodge_b.id}&category={self.category.id}&year={self.today.year}").text
        self.assertIn("Letter of the other lodge", page)
        self.assertNotIn("Letter for all", page)
        self.assertNotIn("Letter for all", self.url_open(f"{URL}?year={self.today.year - 1}").text)
        self.assertEqual(self.url_open(f"{URL}?year=abc&body=-1&category=%27").status_code, 200)

    def test_below_the_degree_it_does_not_exist(self):
        self._login(self.portal_novice)
        page = self.url_open(URL).text
        self.assertIn("Letter for all", page)
        self.assertNotIn("Letter of keepers", page)
        self.assertNotIn("Letter of the other lodge", page)
        counters = self.make_jsonrpc_request("/my/counters", {"counters": ["fraternity_document_count"]})
        self.assertEqual(counters["fraternity_document_count"], 1)
        missing = self.url_open(f"{URL}/99999999")
        self.assertEqual(missing.status_code, 404)
        for document in (self.reserved, self.of_lodge_b, self.draft):
            for url in (f"{URL}/{document.id}", self._file_url(document)):
                response = self.url_open(url)
                self.assertEqual(response.status_code, 404, url)
                self.assertNotIn("Letter of", response.text)
            response = self.url_open(f"{URL}/{document.id}/acknowledge", data={"csrf_token": self.csrf_token()})
            self.assertEqual(response.status_code, 404)
        # A file of a forbidden document through the address of an allowed one.
        response = self.url_open(f"{URL}/{self.circular.id}/file/{self.reserved.attachment_ids.id}")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(self._receipt(self.reserved, self.novice_a))

    def test_a_forwarded_link_opens_nothing(self):
        """The address of the file, with the signed link that Odoo gives to
        whoever may read it, opened by a member below the degree and by
        nobody in particular."""
        attachment = self.reserved.attachment_ids
        raw, thumbnail = attachment._get_raw_access_token(), attachment._get_thumbnail_token()
        urls = [
            f"/web/content/{attachment.id}",
            f"/web/content/{attachment.id}?download=true",
            f"/web/content/{attachment.id}?access_token={raw}",
            f"/web/content/{attachment.id}?access_token=x",
            f"/web/content?model=ir.attachment&id={attachment.id}&field=raw&access_token={raw}",
            f"/web/content?model=ir.attachment&id={attachment.id}&field=datas",
            f"/web/content/{attachment.id}/name.txt?access_token={raw}",
            f"/web/image/{attachment.id}?access_token={raw}",
            f"/web/image/{attachment.id}?field=thumbnail&access_token={thumbnail}",
            f"/web/image?model=ir.attachment&id={attachment.id}&field=raw&access_token={raw}",
            self._file_url(self.reserved),
        ]
        for user in (None, self.portal_novice, self.portal_both, self.user_low_officer()):
            self.authenticate(None, None) if user is None else self._login(user)
            for url in urls:
                if user == self.portal_both and url == self._file_url(self.reserved):
                    continue
                response = self.url_open(url, allow_redirects=False)
                self.assertNotIn(b"Content of", response.content, url)
                self.assertNotIn("Letter of keepers", str(response.headers), url)
        # Who has the permission opens it from the backend.
        self._login(self.user_secretary_a)
        self.assertEqual(self.url_open(urls[0]).content, b"Content of Letter of keepers")

    def user_low_officer(self):
        self._install(self.novice_a, self.lodge_a, self.office_treasurer, self.today)
        user = self.access_treasurer_a.user_id
        user.password = user.login
        self.env.flush_all()
        return user

    def test_who_is_not_a_member_finds_no_trace(self):
        partner = self.env["res.partner"].create({"name": "Somebody", "email": "somebody@example.com"})
        user = self.env["res.users"].create(
            {"login": "somebody", "password": "somebody", "partner_id": partner.id, "group_ids": [(6, 0, self.env.ref("base.group_portal").ids)]}
        )
        self._login(user)
        self.assertNotIn("fraternity", self.url_open("/my").text)
        self.assertNotIn("Letter", self.url_open(URL).text)

    def setUp(self):
        super().setUp()
        self.user_secretary_a.password = self.user_secretary_a.login

    def csrf_token(self):
        from odoo import http  # noqa: PLC0415

        return http.Request.csrf_token(self)
