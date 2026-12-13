"""Cloud storage backends implementing `opalabot.cloud.base.CloudStorageProvider`.

Modules here are imported lazily by `opalabot.cloud.registry`, so a backend with
an unmet optional dependency never breaks application start-up.
"""
