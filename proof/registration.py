from dataclasses import dataclass

from workshop_errors import WorkshopError


@dataclass(frozen=True)
class PaperSize:
    rows: int
    columns: int

    def __post_init__(self):
        if any(type(value) is not int or value <= 0 for value in (self.rows, self.columns)):
            raise WorkshopError('纸幅须为正整数行列数')

    def contains(self, row, column):
        return 0 <= row < self.rows and 0 <= column < self.columns


@dataclass(frozen=True)
class Registration:
    dr: int
    dc: int

    def __post_init__(self):
        if type(self.dr) is not int or type(self.dc) is not int:
            raise WorkshopError('套准偏移须为整数格')


def translate_cell(cell, registration):
    row, column = cell
    return row + registration.dr, column + registration.dc
