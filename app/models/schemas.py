from typing import List, Union
from pydantic import BaseModel

class TableRow(BaseModel):
    label: str
    values: List[Union[int, float]]
    is_plan: bool = False

class CalculationTable(BaseModel):
    title: str
    rows: List[TableRow]