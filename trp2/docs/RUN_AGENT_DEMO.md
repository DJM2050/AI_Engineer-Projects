# Run the synthetic ClientOps action demo

This example demonstrates the deterministic reference path:

1. Retrieve tenant-scoped synthetic onboarding evidence.
2. Produce a recommendation with an explicit evidence ID.
3. Validate evidence ownership and confidence.
4. Create a write proposal through the default-deny tool policy.
5. Approve the exact payload with a different principal.
6. Execute once against the in-memory `MockCRM` adapter.

No LLM, external network, real CRM, customer data or credentials are used.

## Run

From the repository root:

```bash
cd trp2
python -m pip install -e .
PYTHONPATH=src python examples/run_agent_demo.py
```

Expected output includes the workflow stage, recommendation, evidence ID, approval status and
mock connector receipt. This is a deterministic integration demonstration, not an AI model
benchmark or production deployment.
