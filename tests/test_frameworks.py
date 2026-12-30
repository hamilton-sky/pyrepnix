from pyrepnix.config.settings import Config
from pyrepnix.providers.base import RunInput, detect
from pyrepnix.providers.frameworks import FRAMEWORK_PROVIDERS, _routes
from pyrepnix.repository.detect import detect_repository


def test_frameworks_opt_in(repo):
    ctx = detect_repository(repo.root)
    config = Config()
    assert not any(detect(provider, ctx, config).active for provider in FRAMEWORK_PROVIDERS)
    config.framework_tools = ["fastapi-routes"]
    assert [provider.id for provider in FRAMEWORK_PROVIDERS if detect(provider, ctx, config).active] == [
        "fastapi-routes"
    ]


def test_fastapi_contracts(repo, tmp_path):
    repo.write(
        "app.py",
        """
from fastapi import FastAPI as API
app = API()

@app.get("/items/{item}")
async def first():
    pass

@app.get("/items/{item}")
def second(item):
    pass
""",
    )
    result = _routes(RunInput(detect_repository(repo.root), Config(), [], 10, tmp_path), "fastapi")
    assert result.error is None
    assert {finding.type for finding in result.findings} == {"missing-path-parameter", "duplicate-route"}


def test_flask_methods_and_no_code_execution(repo, tmp_path):
    repo.write(
        "app.py",
        """
import flask
raise RuntimeError("must not import")
app = flask.Flask(__name__)

@app.route("/<int:item>", methods=["GET"])
def first(item):
    pass

@app.post("/<int:item>")
def second(item):
    pass
""",
    )
    result = _routes(RunInput(detect_repository(repo.root), Config(), [], 10, tmp_path), "flask")
    assert not result.error
    assert not result.findings


def test_no_route_evidence(repo, tmp_path):
    repo.write("app.py", "print('no routes')")
    result = _routes(RunInput(detect_repository(repo.root), Config(), [], 10, tmp_path), "fastapi")
    assert result.error


def test_django_deploy_findings(repo, tmp_path, monkeypatch):
    from pyrepnix.providers import frameworks
    from pyrepnix.runners.command import CommandResult

    repo.write("manage.py", "")
    inp = RunInput(detect_repository(repo.root), Config(), [], 10, tmp_path)

    def run(args, cwd, timeout):
        assert args[-4:] == ["check", "--deploy", "--fail-level", "WARNING"]
        assert cwd == repo.root
        return CommandResult(args, "", "?: (security.W004) Configure HSTS.", 1, 1)

    monkeypatch.setattr(frameworks, "run_command", run)
    result = frameworks._django(inp, False)
    assert not result.error
    assert result.findings[0].rule_id == "django-check/security.W004"


def test_django_migration_drift(repo, tmp_path, monkeypatch):
    from pyrepnix.providers import frameworks
    from pyrepnix.runners.command import CommandResult

    repo.write("manage.py", "")
    inp = RunInput(detect_repository(repo.root), Config(), [], 10, tmp_path)

    def run(args, cwd, timeout):
        assert args[-4:] == ["makemigrations", "--check", "--dry-run", "--noinput"]
        return CommandResult(args, "Migrations for 'example':\n  Create model", "", 1, 1)

    monkeypatch.setattr(frameworks, "run_command", run)
    result = frameworks._django(inp, True)
    assert not result.error
    assert result.findings[0].type == "migration-drift"


def test_django_missing_manage(repo, tmp_path):
    from pyrepnix.providers import frameworks

    inp = RunInput(detect_repository(repo.root), Config(), [], 10, tmp_path)
    assert frameworks._django(inp, True).error


def test_separate_factories_and_reassignments(repo, tmp_path):
    repo.write(
        "app.py",
        """
from fastapi import FastAPI

def first():
    app = FastAPI()
    @app.get("/same")
    def route():
        pass
    app = FastAPI()
    @app.get("/same")
    def replacement():
        pass

def second():
    app = FastAPI()
    @app.get("/same")
    def route():
        pass
""",
    )
    result = _routes(RunInput(detect_repository(repo.root), Config(), [], 10, tmp_path), "fastapi")
    assert result.error is None
    assert not result.findings


def test_dynamic_methods_in_literal_list(repo, tmp_path):
    repo.write(
        "app.py",
        """
from flask import Flask
app = Flask(__name__)
@app.route("/", methods=["GET", method])
def route():
    pass
""",
    )
    result = _routes(RunInput(detect_repository(repo.root), Config(), [], 10, tmp_path), "flask")
    assert result.error


def test_fastapi_missing_path_parameter_is_informational(repo, tmp_path):
    repo.write(
        "app.py",
        """
from fastapi import FastAPI
app = FastAPI()
@app.get("/{item}")
def route():
    pass
""",
    )
    result = _routes(RunInput(detect_repository(repo.root), Config(), [], 10, tmp_path), "fastapi")
    assert result.findings[0].severity == "info"
