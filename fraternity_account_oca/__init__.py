from . import models, wizards


def post_init_hook(env):
    """The treasuries created before get the format for their bank files."""
    env["fraternity.treasury"].search([])._set_sheet_mapping()
