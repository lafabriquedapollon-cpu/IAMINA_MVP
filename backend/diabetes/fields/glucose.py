"""PostgreSQL candidate: one canonical numeric column, legacy field contract intact."""
from django.db import models


class CanonicalGlucoseField(models.DecimalField):
    """Use lossless PostgreSQL numeric; legacy paths still validate as before.

    The versioned writer validates the exact Decimal independently, not via the
    old two-decimal form/field validator. PostgreSQL's migration trigger
    preserves legacy rounding and refuses inconsistent evidence. SQLite
    retains the original field type and is not an exact-write target.
    """

    def db_type(self, connection):
        if connection.vendor == "postgresql":
            return "numeric"
        return super().db_type(connection)

    def get_db_prep_value(self, value, connection, prepared=False):
        if connection.vendor == "postgresql":
            return self.to_python(value)
        return super().get_db_prep_value(value, connection, prepared)
