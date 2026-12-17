# app/models/calculation.py
from datetime import datetime
import uuid
from typing import List
from sqlalchemy import Column, String, DateTime, ForeignKey, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship, declared_attr
from sqlalchemy.ext.declarative import declared_attr
from app.database import Base

def compute_result(calculation_type: str, inputs) -> float:
    if not isinstance(inputs, list):
        raise ValueError("Inputs must be a list of numbers.")
    if len(inputs) < 2:
        raise ValueError("Inputs must be a list with at least two numbers.")
    calc = (calculation_type or "").lower()
    if calc == "addition":
        return sum(inputs)
    if calc == "subtraction":
        result = inputs[0]
        for value in inputs[1:]:
            result -= value
        return result
    if calc == "multiplication":
        result = 1
        for value in inputs:
            result *= value
        return result
    if calc == "division":
        result = inputs[0]
        for value in inputs[1:]:
            if value == 0:
                raise ValueError("Cannot divide by zero.")
            result /= value
        return result
    raise ValueError(f"Unsupported calculation type: {calculation_type}")
class AbstractCalculation:
    """Abstract base class for calculations"""
    
    @declared_attr
    def __tablename__(cls):
        return 'calculations'

    @declared_attr
    def id(cls):
        return Column(
            UUID(as_uuid=True), 
            primary_key=True, 
            default=uuid.uuid4,
            nullable=False
        )

    @declared_attr
    def user_id(cls):
        return Column(
            UUID(as_uuid=True), 
            ForeignKey('users.id', ondelete='CASCADE'),
            nullable=False,
            index=True
        )

    @declared_attr
    def type(cls):
        return Column(
            String(50), 
            nullable=False,
            index=True
        )

    @declared_attr
    def inputs(cls):
        return Column(
            JSON, 
            nullable=False
        )

    @declared_attr
    def created_at(cls):
        return Column(
            DateTime, 
            default=datetime.utcnow,
            nullable=False
        )

    @declared_attr
    def updated_at(cls):
        return Column(
            DateTime, 
            default=datetime.utcnow,
            onupdate=datetime.utcnow,
            nullable=False
        )

    @declared_attr
    def user(cls):
        return relationship("User", back_populates="calculations")

    @classmethod
    def create(cls, calculation_type: str, user_id: uuid.UUID, inputs: List[float]) -> "Calculation":
        """Factory method to create calculations"""
        calculation_classes = {
            'addition': Addition,
            'subtraction': Subtraction,
            'multiplication': Multiplication,
            'division': Division,
        }
        calculation_class = calculation_classes.get(calculation_type.lower())
        if not calculation_class:
            raise ValueError(f"Unsupported calculation type: {calculation_type}")
        return calculation_class(user_id=user_id, inputs=inputs)

    def get_result(self) -> float:
        """Method to compute calculation result"""
        return compute_result(self.type, self.inputs)

    @property
    def result(self) -> float:
        """Not a database column: computed every time it is read."""
        return self.get_result() 
    
    def __repr__(self):
        return f"<Calculation(type={self.type}, inputs={self.inputs})>"

class Calculation(Base, AbstractCalculation):
    """Base calculation model"""
    __mapper_args__ = {
        "polymorphic_on": "type",
        "polymorphic_identity": "calculation",
        #"with_polymorphic": "*"
    }

class Addition(Calculation):
    """Addition calculation"""
    __mapper_args__ = {"polymorphic_identity": "addition"}

class Subtraction(Calculation):
    """Subtraction calculation"""
    __mapper_args__ = {"polymorphic_identity": "subtraction"}

class Multiplication(Calculation):
    """Multiplication calculation"""
    __mapper_args__ = {"polymorphic_identity": "multiplication"}

class Division(Calculation):
    """Division calculation"""
    __mapper_args__ = {"polymorphic_identity": "division"}

