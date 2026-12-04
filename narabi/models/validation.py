"""Compatibility imports for `narabi.models.validation`.

Implementation lives in `narabi.core.models.validation`.

>>> from narabi.core.models.validation import FieldError as original
>>> assert FieldError is original
"""

from narabi.core.models.validation import FieldError as FieldError
from narabi.core.models.validation import ValidationError as ValidationError
from narabi.core.models.validation import ValidationResult as ValidationResult
from narabi.core.models.validation import configure_validation as configure_validation
from narabi.core.models.validation import convert as convert
from narabi.core.models.validation import normalize as normalize
from narabi.core.models.validation import prefix_errors as prefix_errors
from narabi.core.models.validation import validate as validate
from narabi.core.models.validation import validation_rules as validation_rules
