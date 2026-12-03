from proof.layers import LayerGrid, normalize_layers
from proof.registration import translate_cell
from workshop_errors import WorkshopError


class OutsidePaper(WorkshopError):
    code = 'outside_paper'

    def __init__(self, layer, source, translated):
        self.layer = layer
        self.source = source
        self.translated = translated
        super().__init__(f'图层 {layer} 的格位 {source} 平移到 {translated} 后越幅')


def calculate_coverage(layers, size, registration):
    coverage = []
    for layer in normalize_layers(layers):
        translated = []
        for cell in layer.cells:
            position = translate_cell(cell, registration)
            if not size.contains(*position):
                raise OutsidePaper(layer.name, cell, position)
            translated.append(position)
        coverage.append(LayerGrid(layer.name, tuple(sorted(translated))))
    return tuple(coverage)
