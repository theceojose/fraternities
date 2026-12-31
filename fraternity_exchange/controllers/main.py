import logging
import threading
import time
from collections import defaultdict, deque

from werkzeug.exceptions import RequestEntityTooLarge

from odoo import SUPERUSER_ID, http
from odoo.exceptions import UserError
from odoo.http import request

from ..envelope import MAX_BYTES, PATH, EnvelopeError

_logger = logging.getLogger(__name__)

PERIOD = 60  # seconds
MAX_LETTERS = 120  # of an address in that time
MAX_REFUSED = 15
MAX_ADDRESSES = 10000
LOCAL = ("127.0.0.1", "::1")


class Limiter:
    """How many letters each address has sent lately, in this process."""

    def __init__(self):
        self.moments = defaultdict(deque)
        self.lock = threading.Lock()

    def count(self, key):
        now = time.monotonic()
        with self.lock:
            moments = self.moments[key]
            while moments and moments[0] < now - PERIOD:
                moments.popleft()
            return len(moments)

    def add(self, key):
        with self.lock:
            if len(self.moments) > MAX_ADDRESSES:
                self.moments.clear()  # better to forget than to fill the memory
            self.moments[key].append(time.monotonic())

    def clear(self):
        self.moments.clear()


limiter = Limiter()


class FraternityExchange(http.Controller):
    """The only address that this system opens to others.

    It never says why it refuses: an unknown sender, a false signature and a
    connection that has been cut give the same answer.
    """

    @http.route(
        PATH,
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
        sitemap=False,
        max_content_length=MAX_BYTES,
    )
    def receive(self, **_kwargs):
        address = request.httprequest.remote_addr or "?"
        if limiter.count(address) >= MAX_LETTERS or limiter.count(("refused", address)) >= MAX_REFUSED:
            return self._answer({"error": "too many requests"}, 429)
        limiter.add(address)
        if not self._is_private_channel(address):
            _logger.warning("Exchange: letter without HTTPS from %s. If there is a proxy in front, set proxy_mode.", address)
            return self._refuse(address)
        try:
            if not request.httprequest.content_length or request.httprequest.mimetype != "application/json":
                raise EnvelopeError("no content or not JSON")
            raw = request.httprequest.get_data()  # kept: Odoo may repeat the request
            # As the superuser and without the context or the cookies of who calls.
            peers = request.env["fraternity.peer"].with_user(SUPERUSER_ID).with_context({"lang": self._get_lang()})
            with request.env.cr.savepoint() as savepoint:
                try:
                    return self._answer(peers._answer_letter(raw))
                except EnvelopeError as error:
                    if not getattr(error, "keep", False):
                        savepoint.rollback()
                    _logger.warning("Exchange: letter from %s refused: %s", address, error)
                    return self._refuse(address)
        except RequestEntityTooLarge:
            return self._answer({"error": "too big"}, 413)
        except EnvelopeError as error:
            _logger.warning("Exchange: letter from %s refused: %s", address, error)
            return self._refuse(address)
        except UserError as error:
            # Something of this system. Odoo would send its text.
            _logger.error("Exchange: letter from %s without an answer: %r", address, str(error))
            return self._refuse(address)
        except ConnectionError:
            return self._answer({"error": "busy"}, 503)

    def _get_lang(self):
        company = request.env["res.company"].sudo().search([], order="id", limit=1)
        return company.partner_id.lang or "en_US"

    def _is_private_channel(self, address):
        if request.httprequest.scheme == "https":
            return True
        return address in LOCAL and request.env["fraternity.peer"]._allows_local()

    def _refuse(self, address):
        limiter.add(("refused", address))
        return self._answer({"error": "refused"}, 403)

    def _answer(self, data, status=200):
        return request.make_json_response(data, status=status, headers=[("Cache-Control", "no-store")])
