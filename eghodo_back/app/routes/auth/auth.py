from flask import current_app, request
from flask_restful import Resource

from app.models import user
from app.routes.common import data_response, error_response, invalid, json_body
from app.services import auth, emails
from app.utils.text_action import clean, clean_email

QUARTER = 15 * 60


def password_problem(password):
    return "" if isinstance(password, str) and 10 <= len(password) <= 200 else "Use at least 10 characters."


def busy():
    return error_response("TOO_MANY_TRIES", "Too many tries. Wait 15 minutes.", 429)


class Sign_Up(Resource):
    def post(self):
        if auth.too_many("sign_up", request.remote_addr, 20, QUARTER):
            return busy()
        body = json_body()
        email, company = clean_email(body.get("email")), clean(body.get("company"), 80)
        fields = {}
        if not company:
            fields["company"] = "Enter the name of your company."
        if not email:
            fields["email"] = "Enter an email address."
        if password_problem(body.get("password")):
            fields["password"] = password_problem(body.get("password"))
        if fields:
            return invalid(**fields)
        account = user.create(email, body["password"], company)
        if not account:
            return invalid(email="There is already an account with this email. Log in instead.")
        return data_response({"token": auth.new_token(account)}, 201)


class Log_In(Resource):
    def post(self):
        body = json_body()
        email, password = clean_email(body.get("email")), body.get("password")
        # Counted for the account and for the caller, so neither guessing one nor many accounts works.
        if auth.too_many("log_in", email, 8, QUARTER) or auth.too_many("log_in_from", request.remote_addr, 40, QUARTER):
            return busy()
        account = user.with_password(email, password if isinstance(password, str) else "")
        if not account:
            return error_response("WRONG_LOGIN", "The email or password is wrong.", 401)
        auth.forget_tries("log_in", email)
        return data_response({"token": auth.new_token(account)})


class Forgot_Password(Resource):
    def post(self):
        if auth.too_many("forgot", request.remote_addr, 5, QUARTER):
            return busy()
        if not current_app.config["MAIL_READY"]:
            message = "Emails are not set up yet. The README shows how to reset a password in the terminal."
            return error_response("NO_MAIL", message, 503)
        account = user.find_by_email(clean_email(json_body().get("email")))
        if account:
            link = f"{current_app.config['PUBLIC_URL']}/new-password#{auth.reset_token(account)}"
            text = f"Choose a new password for Eghodo here:\n\n{link}\n\nThe link works for one hour. If you did not ask for it, do nothing."
            emails.queue(account["_id"], account["email"], "Choose a new Eghodo password", text)
        # The same answer for every address, so nobody can find out who has an account.
        return data_response({"sent": True})


class New_Password(Resource):
    def post(self):
        body = json_body()
        token = body.get("token")
        account = auth.account_from_reset(token) if isinstance(token, str) else None
        if not account:
            return error_response("OLD_LINK", "This link is too old. Ask for a new one.", 410)
        if password_problem(body.get("password")):
            return invalid(password=password_problem(body.get("password")))
        user.set_password(account["_id"], body["password"])
        return data_response({"token": auth.new_token(user.find(account["_id"]))})


def register_routes(api):
    api.add_resource(Sign_Up, "/api/auth/sign-up")
    api.add_resource(Log_In, "/api/auth/log-in")
    api.add_resource(Forgot_Password, "/api/auth/forgot-password")
    api.add_resource(New_Password, "/api/auth/new-password")
