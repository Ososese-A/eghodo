"""Commands for the terminal. Run them from eghodo_back, for example `flask --app main backup`."""

import click

from app.models import user
from app.services import ai, backup
from app.utils.text_action import clean_email


def register_commands(app):
    @app.cli.command("backup")
    def make_backup():
        """Save the database to one file. Copy the eghodo_data folder as well, because it holds the uploads."""
        click.echo(f"Saved {backup.create()}")

    @app.cli.command("restore")
    @click.argument("path", type=click.Path(exists=True, dir_okay=False))
    @click.confirmation_option(prompt="This replaces everything in the database now. Carry on?")
    def restore(path):
        """Replace the database with a backup file."""
        try:
            counts = backup.restore(path)
        except (ValueError, OSError) as error:
            raise click.ClickException(f"The backup was not restored: {error}") from error
        click.echo(", ".join(f"{count} {name}" for name, count in counts.items()))

    @app.cli.command("reset-password")
    @click.argument("email")
    @click.password_option()
    def reset_password(email, password):
        """Choose a new password when emails are not set up."""
        account = user.find_by_email(clean_email(email))
        if not account:
            raise click.ClickException("There is no account with this email.")
        if len(password) < 10:
            raise click.ClickException("Use at least 10 characters.")
        user.set_password(account["_id"], password)
        click.echo("The password is changed.")

    @app.cli.command("check-ai")
    def check_ai():
        """Say which model and engine the offline AI would use."""
        state = ai.describe()["offline"]
        if not state["ready"]:
            raise click.ClickException(state["problem"])
        click.echo(f"Offline AI: {state['model']} in {state['folder']}")
