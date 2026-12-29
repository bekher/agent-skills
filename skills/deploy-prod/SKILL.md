---
name: deploy-prod
description: Plan a production release through GitHub Actions, obtain one scoped human approval, and monitor the approved workflow dispatches in Claude Code.
---

# Production release

Use this flow only with the operator's installed hook and trusted workflow. Inspect the actual workflow, required inputs, environment protections and authorization before proposing any dispatch. Confirm it deploys the supplied immutable revision. A workflow ref can move independently of the application revision.

1. Show the repositories, changes, full SHAs, test evidence, release order, success criteria and rollback plan. Identify any missing checks. Pause for unresolved risks.
2. Prepare a private temporary JSON file outside the checkout. Use an array of objects such as
   `{"repo":"example/service","workflow":"release.yml","ref":"main","inputs":{"environment":"production","revision":"0123456789abcdef0123456789abcdef01234567"}}`.
   Adapt the input names to the real workflow. Never put secrets in the plan.
3. Ask the operator to inspect it with `prod-deploy-approve --preview --plan /absolute/path`, then run `! prod-deploy-approve 120 --plan /absolute/path --expect DIGEST` themselves in Claude Code using the preview digest. In a terminal omit the bang. Never grant, extend or revoke approval yourself. The human grant is sufficient for the agreed release.
4. Use only the exact dispatch lines from the approved preview, individually and in order. Stop on denial, drift, uncertain dispatch or failed verification. Never switch dispatch methods or retry blindly. Ask for a new grant for a changed plan.
5. Match the run to the dispatch and verify the deployed revision and health after each step. Report run URLs, observed revisions, remaining risks and the human revocation command. A successful launch alone cannot establish success.
