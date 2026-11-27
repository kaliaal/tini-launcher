"""Lambda code for the tini launcher compatibility service.

Two functions share this package:

* handlers.ingest   POST /v1/reports        store a launch report, update scores
* handlers.presets  GET  /v1/presets/{game} best-rated settings for a game and chip

Only the Python standard library and boto3 (bundled in the Lambda runtime)
are used, so the deployment package is just this folder.
"""
