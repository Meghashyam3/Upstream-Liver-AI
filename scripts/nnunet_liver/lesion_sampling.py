"""An opt-in 50/50 mixture of existing tumor centers and component-balanced centers.

Only training sampling metadata changes. Labels, losses, random/liver patches and
validation are unchanged. One/two-voxel fragments retain their original centers
but are not promoted by the component-balanced branch.
"""
import numpy as np
from scipy.ndimage import find_objects, label


def balanced_tumor_locations(seg, original, seed=1234, extra_count=None):
    original = np.asarray(original)
    if original.size == 0:
        return original.copy()
    tumor = np.asarray(seg[0]) == 2
    if not tumor.any():
        raise ValueError('Tumor sampling coordinates exist but the mask has no tumor')
    bounds = []
    for axis in range(tumor.ndim):
        occupied = np.flatnonzero(tumor.any(axis=tuple(i for i in range(tumor.ndim) if i != axis)))
        bounds.append(slice(int(occupied[0]), int(occupied[-1])+1))
    offset = np.asarray([s.start for s in bounds])
    regions, count = label(tumor[tuple(bounds)])
    del tumor
    sizes = np.bincount(regions.ravel(), minlength=count + 1)
    eligible = np.flatnonzero(sizes[1:] > 2) + 1
    if not len(eligible):
        return original.copy()
    rng = np.random.RandomState(seed)
    # Cap the mixture table, but retain uniform probability over original centers.
    n = min(len(original), 10000) if extra_count is None else int(extra_count)
    if n < 1:
        raise ValueError('extra_count must be positive')
    voxel_centers = original[rng.choice(len(original), n, replace=len(original) < n)]
    boxes = find_objects(regions)
    choices = rng.choice(eligible, n, replace=True)
    component_centers = np.empty((n, 4), dtype=np.int64)
    component_centers[:, 0] = 0
    for region_id in np.unique(choices):
        box = boxes[int(region_id) - 1]
        coords = np.argwhere(regions[box] == region_id)
        where = np.flatnonzero(choices == region_id)
        chosen = coords[rng.choice(len(coords), len(where), replace=True)]
        component_centers[where, 1:] = chosen + np.asarray([s.start for s in box]) + offset
    return np.concatenate((voxel_centers, component_centers)).astype(np.int32)


class LesionBalancedDataset:
    """Wrap only the training dataset; cache small center tables per worker."""
    def __init__(self, base):
        self.base = base
        self.identifiers = base.identifiers
        self.cache = {}

    def __getitem__(self, identifier):
        return self.load_case(identifier)

    def load_case(self, identifier):
        data, seg, previous, properties = self.base.load_case(identifier)
        if identifier not in self.cache:
            locations = properties['class_locations'].get(2, [])
            self.cache[identifier] = balanced_tumor_locations(seg, locations)
        properties = dict(properties)
        properties['class_locations'] = dict(properties['class_locations'])
        properties['class_locations'][2] = self.cache[identifier]
        return data, seg, previous, properties
