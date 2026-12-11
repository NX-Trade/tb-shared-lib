"""Base Pydantic Schema."""

from pydantic import BaseModel, ConfigDict


class BaseSchema(BaseModel):
    """Base generic schema with from_attributes=True enabled.

    This ensures that the model can be populated from a SQLAlchemy ORM object.
    """

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
