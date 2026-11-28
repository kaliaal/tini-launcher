"""Lambda code for the tini launcher compatibility service.

Functions that share this package:

* handlers.ingest         POST /v1/reports             store a launch report, update scores
* handlers.presets        GET  /v1/presets/{game}      best-rated settings for a game and chip

Only with the stack's aiDiagnosis flag on:

* diagnose.handler        SQS worker                   ask a model about an unrecognised crash
* handlers.get_diagnosis  GET  /v1/diagnoses/{sig}     cached AI diagnosis for a crash signature

Everything except the diagnose worker uses only the Python standard
library and boto3 (bundled in the Lambda runtime). The worker also needs
the Anthropic SDK, which ships in a Lambda layer built by
cloud/scripts/build_ai_layer.sh.
"""
