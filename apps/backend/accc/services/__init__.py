"""Use cases of the command centre. Each function runs inside a caller-provided session.

Routes and CLI commands open a transaction (``db.write()`` / ``db.read()``),
call a service, and turn the result into a response. Services never commit
and never raise HTTP errors; they raise ``accc.services.errors`` exceptions.
"""
