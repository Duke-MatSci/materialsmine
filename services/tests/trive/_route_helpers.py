"""
Shared fixtures for the Tri-VE Flask route tests (test_routes,
test_routes_e2e). Underscore-prefixed so it is never collected as a test module.

Builds a minimal Flask app registering only the Tri-VE blueprint — this
avoids the FileHandler('/services/services_app.log') crash that create_app()
would hit outside the docker container.
"""
import os
os.environ['OPENBLAS_NUM_THREADS'] = '1'
import sys
import datetime
import jwt
from flask import Flask

# Append the directory above 'tests' to sys.path to find the 'app' module
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from app.trive.routes import trive


def make_app():
    """
    Build a minimal Flask test app that registers only the Tri-VE blueprint,
    avoiding the FileHandler('/services/services_app.log') crash in create_app().
    SECRET_KEY is fixed so we can mint tokens without an .env file.
    """
    app = Flask(__name__)
    app.config['SECRET_KEY'] = 'test-secret'
    app.config['TESTING'] = True
    app.register_blueprint(trive)
    return app


def make_token(secret='test-secret', req_id='test-req-id'):
    """Mint a JWT with the reqId field that token_required expects."""
    payload = {
        'reqId': req_id,
        'exp': datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=600),
    }
    return jwt.encode(payload, secret, algorithm='HS256')
