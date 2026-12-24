# Security

## Report a vulnerability privately

Use GitHub's private vulnerability reporting: open the repository's **Security** tab and choose **Report a
vulnerability**. Please do not open a public issue or pull request for a security problem.

GitHub offers this for public repositories once their owner turns it on. If the button is not there (the repository is
private today), tell the owner directly and privately, and share the details only there.

Please include what you did, what happened, what you expected, the version or commit, and whether data of another
workspace or user was reachable. Do not test against a server or data that is not yours.

No response time is promised: this is a beta without a support organisation. Fixes go to the latest code; there are no
released versions to patch yet.

## What is in scope

The server and its dashboard, the Python SDK and OpenTelemetry mapper, the browser extension, and the container and
Compose files in this repository. A flaw in a dependency is best reported to that project; tell us too if it affects
this one.

## What the design promises, so that a break of it is a vulnerability

- A key reaches only its own workspace.
- Prompts, answers, tool arguments and results are not collected.
- The extension reads no cookie, token or network traffic, and sends nothing anywhere without consent.
- The SDK does not break or noticeably slow your program when the server is unreachable.

Known limits are not vulnerabilities but are listed honestly in the [self-hosting guide](docs/self-hosting.md), the
[privacy policy](docs/privacy-policy.md) and the <!-- check-after-merge --> [security review](docs/security-review.md).
