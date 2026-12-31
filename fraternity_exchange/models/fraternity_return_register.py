"""What a return from outside changes in the register of the superior body."""

import logging

from psycopg2 import IntegrityError, OperationalError

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import mute_logger

from odoo.addons.fraternity.models.fraternity_movement import ALLOWED_FROM
from odoo.addons.fraternity.wizards.import_members_reader import plain

from ..envelope import canonical, digest


_logger = logging.getLogger(__name__)


def is_same_person(name, other):
    """Whether two names share a surname: the first name may be written in many ways."""
    words, others = plain(name), plain(other)
    return words == others or bool(set(words[1:]) & set(others[1:]))


class CheckOnly(Exception):
    """Undoes what the check has written."""


class FraternityReturn(models.Model):
    _inherit = "fraternity.return"

    register_note = fields.Text(string="Found by the Check", readonly=True, copy=False)
    check_pending = fields.Boolean(readonly=True, copy=False, index=True, help="It has just arrived: the check runs in a moment.")

    # Checking and accepting ------------------------------------------------------

    @api.model
    def _from_payload(self, payload, body):
        record = super()._from_payload(payload, body)
        if not record.from_outside:
            # The check takes time: whoever sends the return does not wait for it.
            record.write({"from_outside": True, "check_pending": True})
            self.env.ref("fraternity_exchange.ir_cron_check").sudo()._trigger()
        return record

    @api.model
    def _cron_check(self):
        pending = self.sudo().search([("check_pending", "=", True), ("state", "=", "sent")], order="id")
        for index, record in enumerate(pending, start=1):
            record._check_register()
            self.env["ir.cron"]._commit_progress(1, remaining=len(pending) - index)

    def action_check_register(self):
        """Look again, for example after granting a request."""
        self.ensure_one()
        self.check_access("read")
        self._check_can_answer()
        if self.state != "sent" or not self.from_outside:
            raise UserError(_("Only a received return without an answer can be checked."))
        self.sudo()._check_register()
        return True

    def _check_register(self):
        """Try to apply it, undo it, and keep what was wrong in each line."""
        for record in self.sudo():
            problems = {}
            try:
                with self.env.cr.savepoint():
                    problems = record._apply_lines()
                    raise CheckOnly
            except CheckOnly:
                self.env.invalidate_all()
            record.line_ids.write({"error": False})
            for line, problem in problems.items():
                line.error = problem
            record.write(
                {"check_pending": False, "register_note": record._compare_with_register() if record.type == "annual" else False}
            )

    def _after_answer(self):
        result = super()._after_answer()
        for record in self.filtered(lambda r: r.from_outside and r.state == "accepted"):
            problems = record._apply_lines()
            if problems:
                # Whole or not at all: this undoes the acceptance.
                raise ValidationError(
                    "\n".join(
                        [
                            _("The return cannot enter the register as it is. Give it back with these reasons:"),
                            *(f"{line.sequence}. {line.member_name}: {problem}" for line, problem in problems.items()),
                        ]
                    )
                )
        self._queue_answer("return.answer")
        return result

    def _apply_lines(self):
        """Bring the register up to date with the facts of the return.

        As the superuser: the body has no officers in this system.

        :return: line -> why it is not possible, in plain words.
        """
        self.ensure_one()
        problems = {}
        record = self.with_user(SUPERUSER_ID).with_company(self.company_id).with_context(tracking_disable=True, mail_create_nosubscribe=True)
        if record.type == "officers":
            record._end_missing_officers()
        for line in record.line_ids:
            apply = getattr(record, f"_apply_{line.kind}", None)
            if not apply:
                continue
            try:
                with mute_logger("odoo.sql_db"), self.env.cr.savepoint():
                    apply(line, line.data)
            except (UserError, AccessError) as error:
                problems[line.with_env(self.env)] = str(error)
            except IntegrityError as error:
                _logger.info("Line %s of a return does not fit in the register: %s", line.id, error)
                problems[line.with_env(self.env)] = _("It contradicts something that is already in the register.")
            except OperationalError:
                raise  # somebody else writes at the same time: Odoo repeats it all
            except Exception:  # noqa: BLE001 - a strange line must not stop the returns of the rest
                _logger.exception("Line %s of a return could not be read", line.id)
                problems[line.with_env(self.env)] = _("It could not be read: tell whoever administers the system.")
        return problems

    # Members ------------------------------------------------------------------------

    def _find_membership(self, data):
        membership = self.env["fraternity.membership"].with_context(active_test=False).search([("uuid", "=", data["membership_uuid"])])
        if membership and membership.body_id != self.body_id:
            raise UserError(_("The identifier is already in use."))
        return membership

    def _get_membership(self, data):
        membership = self._find_membership(data)
        if not membership:
            raise UserError(_("This person is not a member of the body in the register: declare the entry first."))
        return membership

    def _find_member(self, data):
        """The person of the register: by identifier, and then by number.

        The number alone is not enough: a wrong one would join two people.
        """
        member = self.env["fraternity.member"].with_context(active_test=False).search([("uuid", "=", data["member_uuid"])])
        number = data.get("member_number")
        if not member and number and self.body_id.type_id.number_policy == "jurisdiction":
            root = self.body_id._get_root()
            found = self.env["fraternity.standing"].search([("order_id", "=", self.order_id.id), ("number", "=", number)]).member_id
            found = found.with_context(active_test=False).filtered(
                lambda m: any(body._get_root() == root for body in m.membership_ids.body_id)
            )
            if found and not is_same_person(data["member_name"], found[:1].name):
                raise UserError(_("The member number %s belongs to another person.", number))
            member = found[:1]
        elif member and not is_same_person(data["member_name"], member.name):
            # Whoever reviews the return reads this name, and not that of the register.
            raise UserError(_("The identifier belongs to another person of the register."))
        if member.blocked:
            raise UserError(_("The data of this person is blocked."))
        return member

    def _open_membership(self, data):
        """Membership of who enters the body, with his person if he is new."""
        membership = self._find_membership(data)
        if membership:
            return membership
        member = self._find_member(data)
        membership = member.membership_ids.filtered(lambda m: m.body_id == self.body_id)
        if membership:
            # It was in the register before the body was connected.
            membership.uuid = data["membership_uuid"]
            return membership
        if not member:
            partner = self.env["res.partner"].create(
                {"name": data["member_name"], "fraternity_owner_company_id": self.body_id.company_id.id}
            )
            member = self.env["fraternity.member"].create({"partner_id": partner.id, "uuid": data["member_uuid"]})
        return self.env["fraternity.membership"].create(
            {"member_id": member.id, "body_id": self.body_id.id, "kind": data["membership_kind"], "uuid": data["membership_uuid"]}
        )

    def _set_missing_number(self, membership, data):
        """In the number the register prevails: only a missing one is taken."""
        if data.get("member_number") and not membership._has_number():
            membership._set_number(data["member_number"])

    def _find_granted(self, kind, data, **values):
        """Request of the body that this superior body granted, for this person."""
        domain = [("body_id", "=", self.body_id.id), ("kind", "=", kind), ("state", "=", "granted")]
        requests = self.env["fraternity.request"].search(domain + [(name, "=", value) for name, value in values.items()])
        return requests.filtered(
            # A candidate and whoever arrives had no identifier as members when it was asked for.
            lambda r: is_same_person(r.subject_name, data["member_name"])
            if kind in ("registration", "entry")
            else r.subject_uuid == data["member_uuid"]
        )[:1]

    def _is_old(self, date):
        """Whether a fact is of before the body began to declare.

        The first load brings the history without its requests and its waits.
        What has happened later follows the rules, whatever the body says.
        """
        first = self.env["fraternity.return"].search(
            [("body_id", "=", self.body_id.id), ("type", "=", "movements"), ("state", "in", ("accepted", "rectified")), ("id", "!=", self.id)],
            order="sent_date, id",
            limit=1,
        )
        return not first or fields.Date.to_date(date) < first.sent_date.date()

    def _is_connected(self):
        """Its requests came through the connection, so they can be checked."""
        return bool(self.env["fraternity.peer"]._for_body(self.body_id, "subordinate"))

    # Lines --------------------------------------------------------------------------

    def _apply_movement(self, line, data):
        Movement = self.env["fraternity.movement"]
        known = Movement.search([("uuid", "=", data["uuid"])])
        if known and known.body_id != self.body_id:
            raise UserError(_("The identifier is already in use."))
        if known:
            line.write({"movement_id": known.id, "membership_id": known.membership_id.id})
            return
        if data.get("reverses"):
            movement = Movement.search([("uuid", "=", data["reverses"]), ("body_id", "=", self.body_id.id)])
            if not movement:
                raise UserError(_("The movement that it cancels is not in the register."))
            movement.action_cancel()
            movement.reversed_by_id.uuid = data["uuid"]
            line.movement_id = movement.reversed_by_id
            return
        movement_type = self._exchange_find("fraternity.movement.type", data["type"], self.order_id)
        if not movement_type or movement_type.kind == "cancellation":
            raise UserError(_("The movement “%s” does not exist in this register.", data["type"]))
        if fields.Date.to_date(data["date"]) > fields.Date.context_today(self):
            raise UserError(_("Its date has not arrived yet."))
        if movement_type.kind == "initial" and not self._is_old(data["date"]):
            raise UserError(_("The initial load is for what happened before the first return: declare the movement that it was."))
        enters = movement_type.kind in ("initial", "admission", "affiliation", "transfer_in")
        membership = self._open_membership(data) if enters else self._get_membership(data)
        if enters:
            membership.kind = data["membership_kind"]
        self._check_movement(movement_type, data)
        self._set_missing_number(membership, data)
        movement = Movement.create(
            {
                "uuid": data["uuid"],
                "membership_id": membership.id,
                "type_id": movement_type.id,
                "date_effective": data["date"],
                "date_end": data.get("date_end"),
                "authorization_ref": data.get("authorization"),
                "authorization_date": data["date"] if data.get("authorization") else False,
                "initial_load": movement_type.kind == "initial",
            }
        )
        allowed = ALLOWED_FROM.get(movement_type.kind)
        state = membership._fold(movement.date_effective)["state"]
        if allowed and state not in allowed:
            labels = dict(membership._fields["state"]._description_selection(self.env))
            raise UserError(_("On that date the membership is “%s” in the register.", labels[state]))
        if not movement._is_allowed_by_order():
            raise UserError(_("The standing of the member in the order does not allow it."))
        movement._record()
        line.write({"movement_id": movement.id, "membership_id": membership.id})
        self._complete_person(membership, data)

    def _check_movement(self, movement_type, data):
        """The number and the authorization are those that were given here."""
        if movement_type.authorization == "registration":
            number = data.get("member_number")
            if not number or (self._is_connected() and not self._find_granted("registration", data, number_given=number)):
                raise UserError(_("The member number was not given by this body: the registration must be asked for first."))
        elif movement_type.authorization == "authorization":
            reference = data.get("authorization")
            granted = reference and any(
                self._find_granted(kind, data, answer_ref=reference, movement_type_id=movement_type.id) for kind in ("movement", "entry")
            )
            if not reference or (self._is_connected() and not granted):
                raise UserError(_("The authorization is missing: it must be asked for first."))

    def _complete_person(self, membership, data):
        """The birth date came with the registration request."""
        request = self._find_granted("registration", data, number_given=data["member_number"]) if data.get("member_number") else None
        member = membership.member_id
        if request and not member.birth_date:
            member.write({"birth_date": request.birth_date, "nationality_id": request.nationality_id.id})

    def _apply_degree(self, line, data):
        Award = self.env["fraternity.degree.award"]
        membership = self._get_membership(data)
        award = Award.search([("uuid", "=", data["uuid"])])
        if award and award.membership_id != membership:
            raise UserError(_("The identifier is already in use."))
        degree = self._exchange_find("fraternity.degree", data["degree"], self.order_id)
        if not degree:
            raise UserError(_("The degree “%s” does not exist in this register.", data["degree"]))
        held = membership.member_id.award_ids.filtered(lambda a: a.state == "done" and a.degree_id == degree)
        line.membership_id = membership
        if data["cancelled"]:
            award = award or held.filtered(lambda a: a.body_id == self.body_id)
            if held and not award:
                raise UserError(_("The degree was received in another body: only that one cancels it."))
            if award.state == "done":
                award.action_cancel()
            return
        if award or held:
            line.award_id = award or held
            return
        if fields.Date.to_date(data["date"]) > fields.Date.context_today(self):
            raise UserError(_("Its date has not arrived yet."))
        if membership.state == "ended":
            raise UserError(_("This person is not a member of the body in the register: declare the entry first."))
        is_old = data["initial_load"] and self._is_old(data["date"])
        award = Award.create(
            {
                "uuid": data["uuid"],
                "membership_id": membership.id,
                "degree_id": degree.id,
                "date": data["date"],
                "initial_load": is_old,
                "dispensation": bool(data.get("dispensation")),
                "dispensation_ref": data.get("dispensation"),
                "dispensation_reason": _("Declared by the body.") if data.get("dispensation") else False,
            }
        )
        if not is_old:
            problems = award._get_problems()
            reference = data.get("dispensation")
            if not reference or (self._is_connected() and not self._find_granted("dispensation", data, answer_ref=reference, degree_id=degree.id)):
                problems += award._get_unmet_requirements()
            if problems:
                raise UserError(" ".join(problems))
        award.write({"state": "done"})
        if not is_old:
            award._after_done()
        line.award_id = award

    def _end_missing_officers(self):
        """The roll is whole: who is not in it no longer holds an office."""
        declared = [line.data["uuid"] for line in self.line_ids if line.kind == "officer" and line.data]
        starts = [line.date for line in self.line_ids if line.date]
        terms = self.env["fraternity.office.term"].search(
            [("body_id", "=", self.body_id.id), ("state", "=", "active"), ("uuid", "not in", declared)]
        )
        for term in terms:
            # On the day of the installation of the new ones.
            term._end(max([day for day in starts if day <= self.date_to], default=self.date_to))

    def _apply_officer(self, line, data):
        Term = self.env["fraternity.office.term"]
        membership = self._get_membership(data)
        term = Term.search([("uuid", "=", data["uuid"])])
        if term:
            if term.membership_id != membership:
                raise UserError(_("The identifier is already in use."))
            if term.state != "active":
                raise UserError(_("This term is already over in the register."))
            line.term_id = term
            return
        office = self._exchange_find("fraternity.office", data["office"], self.order_id)
        if not office:
            raise UserError(_("The office “%s” does not exist in this register.", data["office"]))
        term = Term.create(
            {
                "uuid": data["uuid"],
                "membership_id": membership.id,
                "office_id": office.id,
                "date_start": data["date"],
                "date_planned_end": data.get("date_end"),
            }
        )
        problems = term._get_problems()
        if office.single_holder and term._get_predecessors():
            problems.append(_("The office is held by two people in the same roll."))
        if problems:
            raise UserError(" ".join(problems))
        term.state = "active"
        line.write({"term_id": term.id, "membership_id": membership.id})

    def _apply_member(self, line, data):
        """An annual return changes nothing: it confirms what was accepted."""
        membership = self._get_membership(data)
        line.membership_id = membership
        state = membership._fold(self.date_to)["state"]
        if state != data["state"]:
            labels = dict(membership._fields["state"]._description_selection(self.env))
            raise UserError(_("In the register it is “%s”.", labels[state]))

    def _compare_with_register(self):
        """Members of the register that the annual return does not have."""
        self.ensure_one()
        declared = {line.data["membership_uuid"] for line in self.line_ids if line.kind == "member" and line.data}
        missing = self.env["fraternity.membership"].search([("body_id", "=", self.body_id.id), ("blocked", "=", False)]).filtered(
            lambda m: m.uuid not in declared and m._fold(self.date_to)["state"] in ("active", "leave", "suspended")
        )
        if not missing:
            return False
        return _("They are in the register and not in the return: %s.", ", ".join(missing.mapped("member_name")))

    # The register prevails in the number and in the standing ------------------------------

    @api.model
    def _collect_register(self, peer):
        """Queue the numbers and the standing of the members, when they change."""
        memberships = self.env["fraternity.membership"].sudo().search(
            [("body_id", "=", peer.body_id.id), ("blocked", "=", False), ("state", "in", ("active", "leave", "suspended"))], order="id"
        )
        payload = {
            "members": [
                {"membership_uuid": m.uuid, "number": m.number or None, "standing": self._get_standing_told(m)} for m in memberships
            ]
        }
        Message = self.env["fraternity.exchange.message"].sudo()
        last = Message.search([("peer_id", "=", peer.id), ("type", "=", "register"), ("direction", "=", "out")], order="id desc", limit=1)
        if memberships and last.sha256 != digest(canonical(payload)):
            Message._queue(peer, "register", payload, subject="register", by_hand=False)

    @api.model
    def _get_standing_told(self, membership):
        """Only what others have recorded: the body knows what it declared itself."""
        fold = membership.standing_id._fold(ignoring=membership)
        if fold["state"] == "deceased":
            return "deceased"
        return "active" if fold["state"] in ("active", "unattached") else "restricted"

    @api.model
    def _from_register(self, payload, body):
        """The superior register says which number and standing each one has."""
        memberships = self.env["fraternity.membership"].sudo().with_context(active_test=False)
        for line in payload["members"]:
            membership = memberships.search([("uuid", "=", line["membership_uuid"]), ("body_id", "=", body.id), ("blocked", "=", False)])
            standing = membership.standing_id
            if not standing:
                continue
            if line.get("number") and membership.number != line["number"]:
                if body.type_id.number_policy == "body":
                    membership.body_number = line["number"]
                else:
                    standing._check_number_free(line["number"], body._get_root())
                    standing.number = line["number"]
            if (standing.superior_state or "active") != line["standing"]:
                standing.superior_state = line["standing"]
                # Its office and its portal follow, as with any other movement.
                standing.member_id.term_ids.filtered(lambda t: t.state == "active")._sync_accesses()
                standing.member_id.membership_ids._after_refresh()
                membership._notify_officers("secretary", _("The standing of this member in the order has changed: review the membership."))
        return memberships
