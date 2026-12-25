from app import create_app
from app.services import jobs

if __name__ == "__main__":
    with create_app().app_context():
        jobs.work_forever()
