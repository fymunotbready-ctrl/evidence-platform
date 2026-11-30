# Subprocessors

The default deployment runs on one host you control. There are no mandatory
third-party processors.

| Subprocessor | Purpose | Data | Region | Required? |
|---|---|---|---|---|
| _(none by default)_ | | | | |

## Optional

| Service | When it is used | Data sent | Turned on by |
|---|---|---|---|
| Your chosen model provider | Only if the AI check is set to `hosted` | One question and one evidence sentence per check | `EP_LLM_PROVIDER=hosted` and `EP_LLM_URL` |
| Your hosting provider | Always, as the machine the service runs on | Everything stored, under your account | Deployment choice |

Update this table before enabling a hosted provider for a customer. The operator of
the deployment is responsible for keeping it accurate, and for giving customers notice
before adding a subprocessor as described in [DPA.md](DPA.md).
