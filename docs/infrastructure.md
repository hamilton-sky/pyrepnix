# Infrastructure configuration checks

PyRepnix can run two optional infrastructure configuration scanners as part of `code-security`. Select the installed tools explicitly in `pyproject.toml`.

```toml
[tool.pyrepnix.infrastructure]
tools = ["checkov", "trivy"]
```

Install the desired tools separately using their supported installation methods and make their binaries available in the project's virtual environment or on `PATH`. PyRepnix never installs them or executes them during audit or preview.

```sh
pyrepnix audit
pyrepnix check code-security --plan
pyrepnix check code-security
```

- Checkov scans Terraform (including plans), CloudFormation, Dockerfiles, Kubernetes and ARM configuration using local built-in rules. Remote Terraform module downloads, Prisma Cloud downloads and result uploads are disabled.
- Trivy scans local Dockerfiles, CloudFormation, Kubernetes and Azure ARM configuration. It runs with filesystem misconfiguration scanning, offline mode, database and policy updates disabled, and version checks and telemetry disabled. Terraform scanning is excluded because Trivy can download remote modules even in offline mode. Use Checkov for Terraform.

PyRepnix supplies its own scanner configuration and removes recognized scanner-specific environment variables from the subprocess environment. The checks use locally available policies. They do not run custom policies configured in the repository, scan container images, provision cloud resources or run dependency and secret scanners through these providers. Trivy uses a temporary cache and local bundled checks where supported by the installed version.

Findings include the rule ID, severity and source location when available. A missing executable, unsupported flags or report format, malformed or incomplete output, and execution failures produce a check error. Repository-wide checks rerun for `--changed` because infrastructure files may reference one another.

See [Checkov's CLI reference](https://www.checkov.io/2.Basics/CLI%20Command%20Reference.html), [Trivy's filesystem CLI reference](https://trivy.dev/docs/latest/guide/references/configuration/cli/trivy_filesystem/) and [Trivy's Terraform module behavior](https://trivy.dev/docs/latest/guide/coverage/iac/terraform/) for the underlying tool options.
