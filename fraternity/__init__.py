from . import controllers, models, wizards


def post_init_hook(env):
    """Close the doors that Odoo leaves open for membership data."""
    # Free sign-up would tell a stranger that the page belongs to somebody.
    env["ir.config_parameter"].set_param("auth_signup.invitation_scope", "b2b")
    # Whoever may write a placeholder in a template reads the whole database.
    env["ir.config_parameter"].set_param("mail.restrict.template.rendering", True)
    # Every internal user joins this channel, so each lodge would see the others.
    channel = env.ref("mail.channel_all_employees", raise_if_not_found=False)
    if channel:
        # Without groups, because a change of user fills an archived one too.
        channel.write({"group_ids": [(5,)], "active": False})
        channel.channel_member_ids.unlink()
    # Contacts that existed before the module: fill the visibility field.
    env["res.partner"].with_context(active_test=False).search([])._compute_fraternity_company_ids()
