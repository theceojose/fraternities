from . import models, wizards


def post_init_hook(env):
    """Connect the catalogue of an order that was installed before."""
    everything = {"active_test": False}
    env["fraternity.office"].with_context(**everything).search([("access_role", "=", False)])._set_superior_roles()
    types = env["fraternity.movement.type"].with_context(**everything).search([])
    types._set_regularization()
    # They look for the offices, which had no access until the line above.
    types._compute_authority_role()
    env["fraternity.degree.rule"].with_context(**everything).search([])._compute_dispensation_role()
