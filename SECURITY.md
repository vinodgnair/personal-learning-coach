# Security policy

## Application deployment

The coach is designed for single-user, local execution. Use the default loopback listener and keep learning data, configuration, credentials, recordings and backups private. An explicitly configured local model endpoint receives the learner text required for assessment. Use a trusted network and HTTPS when connecting to another device.

## Reporting vulnerabilities

Use GitHub's private vulnerability reporting feature for this repository when available. Include the affected version, configuration, steps to reproduce and a description of the impact. Use synthetic learner content for reproduction and omit credentials, private recordings, resumes and other personal data from reports.

## Dependency maintenance

See the dependency verification and vulnerability audit workflow in [AGENTS.md](AGENTS.md). The pinned Python requirements include artifact hashes, and security findings are reviewed before release.
