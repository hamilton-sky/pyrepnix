# Framework checks

Select the integrations relevant to your project in pyproject.toml.

```toml
[tool.pyrepnix.framework]
tools = ["django-check", "django-migrations", "fastapi-routes", "flask-routes"]
```

Run `pyrepnix check framework` to execute the selected checks, or add
`--plan` to see the planned tasks without executing them.

- `django-check` runs `manage.py check --deploy --fail-level WARNING`.
  Review the reported Django system check codes with the deployment settings.
- `django-migrations` runs `manage.py makemigrations --check --dry-run --noinput`.
  Generate and commit missing migrations separately when drift is reported.

Django checks require a usable Python environment with Django installed, a single
manage.py in the project scope, and working settings. Use `-C` to select a project directory when multiple manage.py files exist. They execute project code,
including app initialization and custom system checks. Use a trusted project and
an appropriate environment for checks. The migration check may contact the
configured database.

- `fastapi-routes` parses literal decorators on locally constructed FastAPI and APIRouter
  instances.
- `flask-routes` parses literal decorators on locally constructed Flask and Blueprint
  instances.

Both route checks look for duplicate method/path registrations on the same object
in a module and missing named path parameters in handler signatures. FastAPI reports missing parameters as informational because dependencies may consume them. They inspect
source ASTs without importing the application or starting a server. Dynamic
routes and missing literal route evidence produce check errors. Imported routers,
runtime registrations, mounts, decorator wrappers, prefix composition, and
cross-module route conflicts require separate runtime tests.
