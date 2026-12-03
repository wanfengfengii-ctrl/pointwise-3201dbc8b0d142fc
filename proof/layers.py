from dataclasses import dataclass

from workshop_errors import WorkshopError, require_text


@dataclass(frozen=True)
class LayerGrid:
    name: str
    cells: tuple[tuple[int, int], ...]


def normalize_layers(layers):
    if not isinstance(layers, (list, tuple)) or not layers:
        raise WorkshopError('至少需要一个图层')
    normalized = []
    names = set()
    for layer in layers:
        if isinstance(layer, LayerGrid):
            name, cells = layer.name, layer.cells
        elif isinstance(layer, dict) and layer.keys() == {'name', 'cells'}:
            name, cells = layer['name'], layer['cells']
        else:
            raise WorkshopError('每个图层须提供名称和格位')
        name = require_text(name, '图层名')
        if name in names:
            raise WorkshopError(f'图层名重复 {name}')
        if not isinstance(cells, (list, tuple)) or not cells:
            raise WorkshopError(f'图层 {name} 没有格位')
        unique = set()
        for cell in cells:
            if (not isinstance(cell, (list, tuple)) or len(cell) != 2
                    or any(type(coordinate) is not int for coordinate in cell)):
                raise WorkshopError(f'图层 {name} 的格位须为整数行列对')
            unique.add(tuple(cell))
        names.add(name)
        normalized.append(LayerGrid(name, tuple(sorted(unique))))
    return tuple(normalized)
