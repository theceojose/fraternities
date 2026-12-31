from . import models, wizards


def post_init_hook(env):
    """The offices of an order that was installed before get their access."""
    env["fraternity.office"].with_context(active_test=False).search([("access_role", "=", False)])._set_superior_roles()
